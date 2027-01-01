const { app, BrowserWindow, Menu, Tray, clipboard, globalShortcut, ipcMain, screen, dialog, shell, powerMonitor, systemPreferences } = require('electron');
const controlIndicator = require('./control-indicator');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const dependencies = require('./dependencies');
const platform = require('./platform');
const serviceProof = require('./service-proof');
const serviceStart = require('./service-start');
const safeUpdate = require('./safe-update');
const artyboxWindow = require('./artybox-window');
const updateNotice = require('./update-notice');
const pageLink = require('./page-link');

// The window stays on top and goes where it was left, which a native Wayland window
// can't ask KDE for, so it runs as an X11 client (XWayland). The flag has to be on the
// command line, so a development run restarts itself with it. ARTY_WAYLAND=1 opts out.
const insideAppImage = /\/\.mount_/.test(process.execPath);
if (process.platform === 'linux' && app.commandLine.getSwitchValue('ozone-platform') !== 'x11' && !process.env.ARTY_WAYLAND && !insideAppImage) {
  app.relaunch({ args: [...process.argv.slice(1), '--ozone-platform=x11'] });
  app.exit(0);
}

const BRIDGE_URL = 'http://127.0.0.1:8765';
const WINDOW_SIZE = { width: 400, height: 640 };
const SCREEN_MARGIN = 24;
const RESTART_DELAYS_MS = [1000, 2000, 5000, 10000, 30000];
const HEALTH_CHECK_MS = 5000;
const STUCK_AFTER_MS = 45000;
const STARTUP_GRACE_MS = 150000;
const LOG_MAX_BYTES = 5 * 1024 * 1024;
// Tray menu > Transparency: how solid the window's background is (the words stay solid).
const TRANSPARENCY_CHOICES = [
  { label: 'Solid', solidity: 1 },
  { label: 'Slightly see-through', solidity: 0.85 },
  { label: 'See-through', solidity: 0.7 },
  { label: 'Very see-through', solidity: 0.5 },
];
const DEFAULT_SOLIDITY = 0.85;
const EXPLAIN_MAX_CHARS = 6000;
const INSTALL_OUTPUT_CHARS = 1500;
const PKEXEC_CANCELLED = new Set([126, 127]);
const PROOF_RETRY_MS = 500;
const PROOF_ATTEMPTS = 120;
const SERVICE_STOP_WAIT_MS = 15000;
const SERVICE_QUIT_WAIT_MS = 13000;
const FAILED_REQUIREMENTS_STAMP = '.arty-requirements-failed';

let win = null;
let tray = null;
let bridge = null;
let quitting = false;
let isFinishingService = false;
let isServiceOver = false;
let restartCount = 0;
let restartTimer = null;
let holdRestarts = false;
let lastHealthy = Date.now();
let bridgeStartedAt = 0;
let solidity = DEFAULT_SOLIDITY;
let bridgeTrusted = false;
const portWarning = serviceProof.createPortWarning();
const updatePreferences = { enabled: true, dismissed: '' };
let shownUpdate = null;
const LEAVING_THE_COMPUTER = ['lock-screen', 'suspend'];
let artyboxWin = null;
let artyboxOpening = false;
let updateChecker = null;

// ---------- the local service (server/arty_server.py) ----------

function backend() {
  if (app.isPackaged) {
    const root = path.join(process.resourcesPath, 'backend');
    return { root, data: app.getPath('userData'), python: platform.pythonExecutable(root, true), script: path.join(root, 'server', 'arty_server.py') };
  }
  const root = path.resolve(__dirname, '..');
  return { root, data: root, python: platform.pythonExecutable(root, false), script: path.join(root, 'server', 'arty_server.py') };
}

/** The local service's access token (see only_local_callers in server/arty_server.py). */
function serviceToken() {
  try {
    return fs.readFileSync(path.join(backend().data, '.arty_token'), 'utf8').trim();
  } catch {
    return ''; // not started yet
  }
}

async function askBridgeForProof() {
  const nonce = serviceProof.newNonce();
  try {
    const response = await fetch(`${BRIDGE_URL}/whoami?nonce=${nonce}`, { signal: AbortSignal.timeout(2000) });
    if (!response.ok) return { answered: true, proven: false };
    const { proof } = await response.json();
    return { answered: true, proven: serviceProof.proofMatches(proof, serviceToken(), nonce) };
  } catch (error) {
    return { answered: error?.name === 'SyntaxError', proven: false };
  }
}

async function bridgeAlive() {
  const { answered, proven } = await askBridgeForProof();
  bridgeTrusted = serviceProof.trustAfterCheck({ proven, answered, childAlive: !!bridge, trusted: bridgeTrusted });
  if (proven) portWarning.reset();
  return proven;
}

async function waitForNewBridgeToProveItself() {
  for (let attempt = 0; attempt < PROOF_ATTEMPTS && bridge && !quitting; attempt += 1) {
    if (await bridgeAlive()) return;
    await new Promise((resolve) => setTimeout(resolve, PROOF_RETRY_MS));
  }
}

async function warnPortTaken() {
  if (quitting || !portWarning.shouldShow()) return;
  const { response } = await dialog.showMessageBox({
    type: 'error', buttons: ['Quit Arty', 'Keep waiting'], defaultId: 0, cancelId: 1,
    title: 'Something else is using Arty’s port',
    message: 'Something else is using Arty’s port',
    detail: `A program that isn’t Arty’s local service is answering on ${BRIDGE_URL}. Arty won’t send it anything, and its window stays locked until its own service answers there. Close that program, or quit Arty.`,
  });
  if (response === 0) app.quit();
}

async function portTakenBySomethingElse() {
  try {
    await fetch(`${BRIDGE_URL}/whoami?nonce=${serviceProof.newNonce()}`, { signal: AbortSignal.timeout(2000) });
    return true;
  } catch {
    return false;
  }
}

async function spawnBridgeOnce() {
  if (await bridgeAlive()) return; // a dev run or an earlier copy already has it
  if (await portTakenBySomethingElse()) {
    bridgeTrusted = false;
    warnPortTaken().catch((error) => console.error(`Arty: port warning failed: ${error}`));
    return;
  }
  if (quitting) return;
  const { root, data, python, script } = backend();
  if (!fs.existsSync(python) || !fs.existsSync(script)) {
    dialog.showErrorBox('Arty can’t find its local service', `Expected:\n  ${python}\n  ${script}\n\nRun ${platform.setupCommand()} in the project folder.`);
    return;
  }
  const logPath = path.join(app.getPath('userData'), 'service.log');
  let output = 'ignore';
  try {
    fs.mkdirSync(path.dirname(logPath), { recursive: true });
    // Keep it from growing forever: start afresh past LOG_MAX_BYTES, keeping one older copy.
    if (fs.existsSync(logPath) && fs.statSync(logPath).size > LOG_MAX_BYTES) fs.renameSync(logPath, `${logPath}.1`);
    output = fs.openSync(logPath, 'a');
    fs.writeSync(output, `\n--- started ${new Date().toISOString()} ---\n`);
  } catch {
    output = 'ignore';
  }
  bridgeTrusted = false;
  bridgeStartedAt = Date.now();
  bridge = spawn(python, [script], {
    cwd: root,
    windowsHide: true,
    stdio: ['ignore', output, output],
    env: { ...process.env, PYTHONUNBUFFERED: '1', ARTY_ROOT: root, ARTY_DATA: data, ARTY_VERSION: app.getVersion() },
  });
  bridge.on('exit', (code) => {
    bridge = null;
    bridgeTrusted = false;
    if (!quitting) scheduleRestart(code);
  });
  waitForNewBridgeToProveItself().catch((error) => console.error(`Arty: checking the new local service failed: ${error}`));
}

const startBridge = serviceStart.singleFlight(spawnBridgeOnce);

function run(command, args, options = {}) {
  return new Promise((resolve) => {
    let output = '';
    let child;
    try {
      child = spawn(command, args, { stdio: ['ignore', 'pipe', 'pipe'], ...options });
    } catch (error) {
      resolve({ code: -1, output: String(error) });
      return;
    }
    child.stdout.on('data', (chunk) => { output += chunk; });
    child.stderr.on('data', (chunk) => { output += chunk; });
    child.on('error', (error) => resolve({ code: -1, output: output + String(error) }));
    child.on('close', (code) => resolve({ code, output }));
  });
}

const updateLog = (line) => console.log(`Arty: ${line}`);

function waitForExit(child, waitMs) {
  return new Promise((resolve) => {
    const giveUp = setTimeout(() => resolve(false), waitMs);
    child.once('exit', () => { clearTimeout(giveUp); resolve(true); });
  });
}

async function stopBridge() {
  const child = bridge;
  if (!child) return;
  const politely = waitForExit(child, SERVICE_STOP_WAIT_MS);
  child.kill('SIGTERM');
  if (await politely) return;
  const forcefully = waitForExit(child, SERVICE_STOP_WAIT_MS);
  child.kill('SIGKILL');
  if (!(await forcefully)) throw new Error('the local service did not stop');
}

function installRequirements(python, requirements, root) {
  return async () => {
    const result = await run(python, ['-m', 'pip', 'install', '--quiet', '-r', requirements], { cwd: root });
    if (result.code !== 0) throw new Error(`pip said: ${result.output.slice(-INSTALL_OUTPUT_CHARS)}`);
  };
}

function readFailedUpdate(failedFile) {
  try {
    return JSON.parse(fs.readFileSync(failedFile, 'utf8'));
  } catch {
    return null;
  }
}

function recordPackageUpdate(result, files, requirements) {
  if (result.status === safeUpdate.KEPT) {
    fs.writeFileSync(files.stamp, dependencies.requirementsStamp(requirements));
    fs.rmSync(files.failed, { force: true });
    return;
  }
  const record = { stamp: dependencies.requirementsStamp(requirements), failedAt: result.failedAt, at: Date.now() };
  if (result.failedAt) fs.writeFileSync(files.failed, JSON.stringify(record));
  dialog.showErrorBox('Arty couldn’t update its Python packages', result.message);
}

async function installInPlace(python, requirements, root, files, message) {
  updateLog(message);
  try {
    await installRequirements(python, requirements, root)();
  } catch (error) {
    dialog.showErrorBox('Arty couldn’t update its Python packages', error.message);
    return;
  }
  fs.writeFileSync(files.stamp, dependencies.requirementsStamp(requirements));
}

async function anotherServiceHoldsThePlace() {
  if (await bridgeAlive()) return 'a local service is already running';
  if (await portTakenBySomethingElse()) return 'another program is using the local service\'s port';
  return '';
}

async function updatePythonPackages() {
  if (app.isPackaged) return;
  const { root, data, python } = backend();
  const requirements = path.join(root, 'server', platform.requirementsName());
  const venv = path.join(root, '.venv');
  const files = { stamp: path.join(venv, '.arty-requirements'), failed: path.join(data, FAILED_REQUIREMENTS_STAMP) };
  const recovery = safeUpdate.recoverInterruptedUpdate({ live: venv, log: updateLog });
  if (recovery.message) dialog.showErrorBox('Arty went back to its earlier packages', recovery.message);
  if (!fs.existsSync(python) || !fs.existsSync(requirements) || !dependencies.requirementsChanged(requirements, files.stamp)) return;
  const stamp = dependencies.requirementsStamp(requirements);
  if (!safeUpdate.shouldRetry({ record: readFailedUpdate(files.failed), stamp, now: Date.now() })) return;
  const holder = await anotherServiceHoldsThePlace();
  if (holder) {
    updateLog(`the package update waits for the next start: ${holder}, so the new packages cannot be checked`);
    return;
  }
  updateLog('installing the local service\'s Python packages (requirements changed)');
  holdRestarts = true;
  try {
    const result = await safeUpdate.updateWithRollback({
      live: venv,
      install: installRequirements(python, requirements, root),
      start: startBridge,
      stop: stopBridge,
      healthy: bridgeAlive,
      healthTimeoutMs: STARTUP_GRACE_MS,
      log: updateLog,
    });
    if (result.status === safeUpdate.UNPROTECTED) await installInPlace(python, requirements, root, files, result.message);
    else recordPackageUpdate(result, files, requirements);
  } finally {
    holdRestarts = false;
  }
}

const skippedFile = () => path.join(app.getPath('userData'), 'skipped-dependencies.json');

function skippedDependencies() {
  try {
    return JSON.parse(fs.readFileSync(skippedFile(), 'utf8'));
  } catch {
    return [];
  }
}

function skipDependencies(items) {
  const skipped = new Set([...skippedDependencies(), ...items.map((item) => item.id)]);
  fs.writeFileSync(skippedFile(), JSON.stringify([...skipped]));
}

async function askMicrophoneAccess() {
  if (!platform.asksMediaAccess()) return;
  if (!dependencies.mediaAccessUndecided(systemPreferences.getMediaAccessStatus('microphone'))) return;
  await systemPreferences.askForMediaAccess('microphone');
}

async function installMissingDependencies() {
  if (process.platform !== 'linux') return;
  const skipped = skippedDependencies();
  const needed = dependencies.missing().filter((item) => !skipped.includes(item.id));
  if (!needed.length) return;
  const manager = dependencies.packageManager();
  const list = needed.map((item) => `• ${item.package}, ${item.purpose}`).join('\n');
  if (!manager || !dependencies.systemProbe().has('pkexec')) {
    const typed = manager ? dependencies.manualCommand(manager, needed) : `Install with your package manager: ${needed.map((item) => item.package).join(', ')}`;
    const { response } = await dialog.showMessageBox({
      type: 'warning', buttons: ['OK', 'Don’t ask again'], defaultId: 0, cancelId: 0, title: 'Arty needs a few things',
      message: 'Arty is missing some things it needs', detail: `${list}\n\nRun this in a terminal:\n${typed}`,
    });
    if (response === 1) skipDependencies(needed);
    return;
  }
  const { response } = await dialog.showMessageBox({
    type: 'question', buttons: ['Install', 'Not now', 'Don’t ask again'], defaultId: 0, cancelId: 1,
    title: 'Arty needs a few things', message: 'Arty is missing some things it needs',
    detail: `${list}\n\nInstall them now? Your computer will ask for your password.`,
  });
  if (response === 2) skipDependencies(needed);
  if (response !== 0) return;
  const [command, ...args] = dependencies.installCommand(manager, needed);
  const result = await run(command, args);
  if (PKEXEC_CANCELLED.has(result.code)) return;
  if (result.code !== 0) {
    dialog.showErrorBox('Arty couldn’t install them', `${result.output.slice(-INSTALL_OUTPUT_CHARS)}\n\nTry it in a terminal:\n${dependencies.manualCommand(manager, needed)}`);
    return;
  }
  if (bridge) bridge.kill('SIGTERM');
  dialog.showMessageBox({ type: 'info', buttons: ['OK'], title: 'Arty', message: 'Installed. Arty has restarted its local service to use them.' });
}

function scheduleRestart(code) {
  if (restartTimer || holdRestarts) return;
  if (Date.now() - lastHealthy > 60000) restartCount = 0;
  if (restartCount >= RESTART_DELAYS_MS.length) {
    console.error(`Arty's local service keeps stopping (last exit ${code}). See ${path.join(app.getPath('userData'), 'service.log')}`);
    return;
  }
  restartTimer = setTimeout(async () => {
    restartTimer = null;
    await startBridge();
  }, RESTART_DELAYS_MS[restartCount++]);
}

function watchBridge() {
  setInterval(async () => {
    if (quitting) return;
    if (await bridgeAlive()) {
      restartCount = 0;
      lastHealthy = Date.now();
    } else if (!bridge && !restartTimer) {
      // It wasn't started by this window (it was already running), and now it's gone.
      await startBridge();
    } else if (bridge && serviceStart.isStuck({ now: Date.now(), lastHealthy, startedAt: bridgeStartedAt, stuckAfterMs: STUCK_AFTER_MS, startupGraceMs: STARTUP_GRACE_MS })) {
      lastHealthy = Date.now();
      try { bridge.kill('SIGKILL'); } catch { /* already gone */ }
    }
  }, HEALTH_CHECK_MS);
}

// ---------- the window ----------

const stateFile = () => path.join(app.getPath('userData'), 'window-state.json');

// ---------- start with the PC (a freedesktop autostart entry, which KDE runs at login) ----------

const autostartFile = () => path.join(app.getPath('home'), '.config', 'autostart', 'arty-desktop.desktop');

function autostartCommand() {
  if (process.env.APPIMAGE) return `"${process.env.APPIMAGE}"`;
  if (app.isPackaged) return `"${process.execPath}"`;
  return `"${path.join(__dirname, 'node_modules', '.bin', 'electron')}" "${__dirname}" --ozone-platform=x11`;
}

function autostartEnabled() {
  return platform.usesLoginItems() ? app.getLoginItemSettings().openAtLogin : fs.existsSync(autostartFile());
}

function setAutostart(enabled) {
  try {
    if (platform.usesLoginItems()) {
      app.setLoginItemSettings({ openAtLogin: enabled });
      return;
    }
    if (!enabled) {
      fs.rmSync(autostartFile(), { force: true });
      return;
    }
    fs.mkdirSync(path.dirname(autostartFile()), { recursive: true });
    const entry = [
      '[Desktop Entry]', 'Type=Application', 'Name=Arty', 'Comment=Arty, your assistant',
      `Exec=${autostartCommand()}`, `Icon=${path.join(__dirname, 'assets', 'icon.png')}`,
      'X-GNOME-Autostart-enabled=true', 'X-KDE-autostart-after=panel',
    ];
    fs.writeFileSync(autostartFile(), `${entry.join('\n')}\n`);
  } catch (error) {
    dialog.showErrorBox('Couldn’t change “Start with the PC”', String(error));
  }
}

function savedBounds() {
  try {
    const saved = JSON.parse(fs.readFileSync(stateFile(), 'utf8'));
    const visible = screen.getAllDisplays().some(({ workArea: area }) =>
      saved.x >= area.x - 50 && saved.y >= area.y - 50 && saved.x < area.x + area.width - 50 && saved.y < area.y + area.height - 50);
    if (typeof saved.solidity === 'number') solidity = saved.solidity;
    if (typeof saved.updateCheck === 'boolean') updatePreferences.enabled = saved.updateCheck;
    if (typeof saved.dismissedUpdate === 'string') updatePreferences.dismissed = saved.dismissedUpdate;
    if (visible) return saved;
  } catch { /* first run */ }
  const area = screen.getPrimaryDisplay().workArea;
  return {
    x: area.x + area.width - WINDOW_SIZE.width - SCREEN_MARGIN,
    y: area.y + area.height - WINDOW_SIZE.height - SCREEN_MARGIN,
    ...WINDOW_SIZE,
  };
}

function saveBounds() {
  if (!win || win.isDestroyed()) return;
  try {
    fs.writeFileSync(stateFile(), JSON.stringify({
      ...win.getBounds(), onTop: win.isAlwaysOnTop(), solidity,
      updateCheck: updatePreferences.enabled, dismissedUpdate: updatePreferences.dismissed,
    }));
  } catch { /* not worth failing over */ }
}

function createWindow() {
  const bounds = savedBounds();
  win = new BrowserWindow({
    x: bounds.x, y: bounds.y, width: bounds.width, height: bounds.height,
    minWidth: 320,
    minHeight: 420,
    frame: false,
    transparent: true,
    backgroundColor: '#00000000',
    alwaysOnTop: bounds.onTop !== false,
    title: 'Arty',
    icon: path.join(__dirname, 'assets', 'icon.png'),
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false },
  });
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (event, address) => { if (address !== win.webContents.getURL()) event.preventDefault(); });
  win.loadFile(path.join(__dirname, 'renderer', 'index.html'));
  win.webContents.on('did-finish-load', () => {
    win.webContents.send('transparency', solidity);
    win.webContents.send('update-notice', shownUpdate);
  });
  win.on('moved', saveBounds);
  win.on('resized', saveBounds);
  win.on('close', (event) => {
    if (quitting) return;
    event.preventDefault(); // closing hides it; quit from the tray
    win.hide();
  });
}

async function showAndListen() {
  if (!win) return;
  win.show();
  win.focus();
  try {
    await askMicrophoneAccess();
  } catch (error) {
    console.error(`Arty: asking for microphone access failed: ${error}`);
  }
  win?.webContents.send('listen');
}

function showAndLook() {
  if (!win) return;
  win.show();
  win.focus();
  win.webContents.send('look');
}

/** Ctrl+Alt+E: Arty explains what was copied (or, failing that, what is highlighted). Only read on request. */
function showAndExplain() {
  if (!win) return;
  const highlighted = process.platform === 'linux' ? clipboard.readText('selection') : '';
  const copied = clipboard.readText().trim() || highlighted.trim();
  win.show();
  win.focus();
  win.webContents.send('explain', copied.slice(0, EXPLAIN_MAX_CHARS));
}

function toggleWindow() {
  if (!win) return;
  if (win.isVisible() && win.isFocused()) win.hide();
  else { win.show(); win.focus(); }
}

function buildTray() {
  tray = new Tray(path.join(__dirname, 'assets', platform.trayIconName()));
  tray.setToolTip('Arty');
  const menu = () => Menu.buildFromTemplate([
    { label: 'Show Arty', accelerator: 'CommandOrControl+Shift+A', click: () => { win.show(); win.focus(); } },
    { label: 'Talk to Arty', accelerator: 'CommandOrControl+Shift+Space', click: showAndListen },
    { label: 'Ask about my screen', accelerator: 'CommandOrControl+Alt+Space', click: showAndLook },
    { label: 'Explain what I copied', accelerator: 'CommandOrControl+Alt+E', click: showAndExplain },
    { type: 'separator' },
    {
      label: 'Keep on top', type: 'checkbox', checked: win.isAlwaysOnTop(),
      click: (item) => { win.setAlwaysOnTop(item.checked); saveBounds(); },
    },
    {
      label: 'Transparency',
      submenu: TRANSPARENCY_CHOICES.map((choice) => ({
        label: choice.label, type: 'radio', checked: choice.solidity === solidity,
        click: () => setSolidity(choice.solidity),
      })),
    },
    { label: 'Start with the PC', type: 'checkbox', checked: autostartEnabled(), click: (item) => setAutostart(item.checked) },
    { label: 'Connect to another Arty…', click: () => { win.show(); win.focus(); win.webContents.send('connect'); } },
    { label: 'Link a phone…', click: () => { win.show(); win.focus(); win.webContents.send('phone-code'); } },
    { label: 'Chrome sites…', click: () => { win.show(); win.focus(); win.webContents.send('chrome-sites'); } },
    { label: 'ArtyBox', click: openArtybox },
    { label: 'Link starfire…', click: () => { win.show(); win.focus(); win.webContents.send('starfire-link'); } },
    { label: 'Wake words…', click: () => { win.show(); win.focus(); win.webContents.send('wake-words'); } },
    { label: 'Quiet hours and watchers…', click: () => { win.show(); win.focus(); win.webContents.send('watch-settings'); } },
    { label: 'Check-ins…', click: () => { win.show(); win.focus(); win.webContents.send('check-ins'); } },
    { label: 'Arty’s PC…', click: () => { win.show(); win.focus(); win.webContents.send('own-pc'); } },
    { label: 'Arty’s settings…', click: () => { win.show(); win.focus(); win.webContents.send('arty-settings'); } },
    { label: 'Let Arty control the screen', type: 'checkbox', checked: screenControlOn, click: (item) => setScreenControl(item.checked) },
    { label: 'Tell me about new versions', type: 'checkbox', checked: updatePreferences.enabled, click: (item) => setUpdateCheck(item.checked) },
    { type: 'separator' },
    { label: 'Quit Arty', click: () => app.quit() },
  ]);
  tray.setContextMenu(menu());
  refreshTrayMenu = () => tray.setContextMenu(menu());
  tray.on('click', toggleWindow);
  win.on('always-on-top-changed', () => tray.setContextMenu(menu()));
}

const ARTYBOX_ERROR_TITLE = 'Arty can’t open ArtyBox';

async function fetchArtyboxLink() {
  if (!bridgeTrusted) throw new Error('Arty’s local service is not trusted yet. Try again in a moment.');
  return artyboxWindow.fetchLink({ fetch, bridgeUrl: BRIDGE_URL, token: serviceToken() });
}

function closeArtybox(message) {
  if (artyboxWin && !artyboxWin.isDestroyed()) artyboxWin.close();
  dialog.showErrorBox(ARTYBOX_ERROR_TITLE, message);
}

function watchArtyboxBrain(window, auth) {
  const proving = artyboxWindow.keepProving({ auth, fetchLink: fetchArtyboxLink, onLost: closeArtybox });
  const recheckAfterWake = () => { proving.recheck(); };
  powerMonitor.on('resume', recheckAfterWake);
  window.on('closed', () => {
    proving.stop();
    auth.revoke();
    powerMonitor.removeListener('resume', recheckAfterWake);
    artyboxWin = null;
  });
}

async function openArtybox() {
  if (artyboxWin && !artyboxWin.isDestroyed()) {
    artyboxWin.show();
    artyboxWin.focus();
    return;
  }
  if (artyboxOpening) return;
  artyboxOpening = true;
  try {
    const link = await fetchArtyboxLink();
    const auth = artyboxWindow.createBrainAuth(link);
    artyboxWin = artyboxWindow.openWindow({ BrowserWindow, link, auth, icon: path.join(__dirname, 'assets', 'icon.png'), onBlocked: closeArtybox });
    watchArtyboxBrain(artyboxWin, auth);
  } catch (error) {
    dialog.showErrorBox(ARTYBOX_ERROR_TITLE, error.message);
  } finally {
    artyboxOpening = false;
  }
}

function showUpdate(notice) {
  shownUpdate = notice;
  win?.webContents.send('update-notice', notice);
}

function setUpdateCheck(enabled) {
  updatePreferences.enabled = enabled;
  saveBounds();
  updateChecker?.refresh();
}

function startUpdateChecks() {
  updateChecker = updateNotice.createUpdateChecker({
    fetch,
    current: app.getVersion(),
    settings: () => ({ ...updatePreferences }),
    show: showUpdate,
    log: (line) => console.info(line),
  });
  updateChecker.start();
}

function setSolidity(value) {
  solidity = value;
  win?.webContents.send('transparency', solidity);
  saveBounds();
}

const CONTROL_BAR = { width: 560, height: 48, top: 8 };
let controlWin = null;
let screenControlOn = false;
let refreshTrayMenu = () => {};

async function serviceCall(route, options = {}) {
  if (!bridgeTrusted) throw new Error('the local service is not trusted yet');
  const response = await fetch(`${BRIDGE_URL}${route}`, {
    ...options,
    headers: { 'X-Arty-Token': serviceToken(), 'Content-Type': 'application/json', ...(options.headers || {}) },
    signal: AbortSignal.timeout(options.timeoutMs || 10000),
  });
  if (!response.ok) throw new Error(`${route} answered ${response.status}`);
  return response.json();
}

function stopControl() {
  serviceCall('/control/stop', { method: 'POST' }).catch((error) => console.error(`Arty: stopping screen control failed: ${error.message}`));
}

function showControlIndicator(state) {
  return new Promise((resolve) => {
    const { width } = screen.getPrimaryDisplay().workAreaSize;
    controlWin = new BrowserWindow({
      width: CONTROL_BAR.width, height: CONTROL_BAR.height,
      x: Math.round((width - CONTROL_BAR.width) / 2), y: CONTROL_BAR.top,
      frame: false, resizable: false, movable: false, skipTaskbar: true, focusable: false, show: false,
      alwaysOnTop: true, backgroundColor: '#8f1d1d', title: 'Arty is controlling the screen',
      webPreferences: { preload: path.join(__dirname, 'control-preload.js'), contextIsolation: true, nodeIntegration: false },
    });
    controlWin.setAlwaysOnTop(true, 'screen-saver');
    controlWin.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    controlWin.webContents.on('will-navigate', (event) => event.preventDefault());
    controlWin.once('ready-to-show', () => {
      controlWin.showInactive();
      globalShortcut.register(controlIndicator.CONTROL_HOTKEY, stopControl);
      resolve();
    });
    controlWin.loadFile(path.join(__dirname, 'renderer', 'control.html'), { query: { hotkey: state.hotkey_shown || '' } });
  });
}

function hideControlIndicator() {
  globalShortcut.unregister(controlIndicator.CONTROL_HOTKEY);
  controlWin?.destroy();
  controlWin = null;
}

const ASIDE_LIMIT_MS = 3000;
let isAside = false;
let hasSteppedAside = false;
let asideTimer = null;

function stepAside() {
  if (win?.isVisible() && (win.isFocused() || hasSteppedAside)) {
    isAside = hasSteppedAside = true;
    win.hide();
  }
  if (isAside) {
    clearTimeout(asideTimer);
    asideTimer = setTimeout(showAgain, ASIDE_LIMIT_MS);
  }
  return hasSteppedAside;
}

function comeBack() {
  hasSteppedAside = false;
  showAgain();
}

function showAgain() {
  if (!isAside) return;
  isAside = false;
  clearTimeout(asideTimer);
  if (!quitting && !win.isVisible()) win.showInactive();
}

function setScreenControl(enabled) {
  serviceCall('/screen-control', { method: 'POST', body: JSON.stringify({ enabled }) })
    .catch((error) => console.error(`Arty: changing screen control failed: ${error.message}`));
}

function watchScreenControl() {
  controlIndicator.followControl({
    fetchState: (after, seconds) => serviceCall(`/control?after=${after}&timeout=${seconds}`, { timeoutMs: (seconds + 5) * 1000 }),
    postShown: (session) => serviceCall('/control/shown', { method: 'POST', body: JSON.stringify({ session }) }).catch(() => {}),
    postAside: (aside, isOut) => serviceCall('/control/aside', { method: 'POST', body: JSON.stringify({ aside, is_aside: isOut }) }).catch(() => {}),
    stepAside,
    comeBack,
    showIndicator: showControlIndicator,
    hideIndicator: hideControlIndicator,
    onEnabled: (enabled) => { screenControlOn = enabled; refreshTrayMenu(); },
    sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    keepGoing: () => !quitting,
  });
}

ipcMain.on('control-stop', stopControl);
ipcMain.on('update-open', () => {
  shell.openExternal(updateNotice.RELEASE_PAGE_URL).catch((error) => console.info(`Arty: opening the download page failed: ${error.message}`));
});
ipcMain.on('open-page', (_event, address) => {
  const url = pageLink.webPageUrl(address);
  if (url) shell.openExternal(url).catch((error) => console.info(`Arty: opening a page failed: ${error.message}`));
});
ipcMain.on('update-dismiss', (_event, version) => {
  if (!shownUpdate || version !== shownUpdate.version) return;
  updatePreferences.dismissed = version;
  saveBounds();
  updateChecker?.refresh();
});
ipcMain.on('hide', () => win?.hide());
ipcMain.on('show', () => { win?.show(); win?.focus(); });
ipcMain.on('token', (event) => { event.returnValue = bridgeTrusted ? serviceToken() : ''; });

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => { win?.show(); win?.focus(); });
  app.whenReady().then(async () => {
    await updatePythonPackages();
    await startBridge();
    watchBridge();
    createWindow();
    installMissingDependencies().catch((error) => console.error(`Arty: checking for missing packages failed: ${error}`));
    buildTray();
    watchScreenControl();
    for (const leaving of LEAVING_THE_COMPUTER) powerMonitor.on(leaving, () => win?.webContents.send('screen-locked'));
    startUpdateChecks();
    globalShortcut.register('CommandOrControl+Shift+Space', showAndListen);
    globalShortcut.register('CommandOrControl+Shift+A', toggleWindow);
    globalShortcut.register('CommandOrControl+Alt+Space', showAndLook);
    if (!globalShortcut.register('CommandOrControl+Alt+E', showAndExplain)) {
      console.error('Ctrl+Alt+E is taken by another app; "Explain what I copied" is still in the tray menu.');
    }
  });
}

async function finishService(child) {
  if (bridgeTrusted) {
    const finished = waitForExit(child, SERVICE_QUIT_WAIT_MS);
    serviceCall('/quit', { method: 'POST' }).catch((error) => console.error(`Arty: asking the local service to finish failed: ${error.message}`));
    if (await finished) return;
  }
  child.kill('SIGTERM');
}

function quitAfterTheService(event) {
  if (isServiceOver) return;
  event.preventDefault();
  if (isFinishingService) return;
  isFinishingService = true;
  win?.hide();
  finishService(bridge).then(() => {
    isServiceOver = true;
    app.quit();
  });
}

app.on('before-quit', (event) => {
  quitting = true;
  saveBounds();
  globalShortcut.unregisterAll();
  if (platform.endsProgramsUnasked(process.platform) && (bridge || isFinishingService)) quitAfterTheService(event);
  else if (bridge) bridge.kill('SIGTERM');
});
app.on('window-all-closed', () => { /* lives in the tray */ });
app.on('activate', () => { win?.show(); win?.focus(); });
