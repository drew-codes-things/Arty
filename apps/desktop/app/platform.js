const path = require('path');

function pythonExecutable(root, packaged, platform = process.platform) {
  if (platform === 'win32') {
    return packaged ? path.join(root, 'python', 'python.exe') : path.join(root, '.venv', 'Scripts', 'python.exe');
  }
  return packaged ? path.join(root, 'python', 'bin', 'python3') : path.join(root, '.venv', 'bin', 'python');
}

function requirementsName(platform = process.platform) {
  if (platform === 'win32') return 'requirements-windows.txt';
  return platform === 'darwin' ? 'requirements-macos.txt' : 'requirements-linux.txt';
}

function setupCommand(platform = process.platform) {
  if (platform === 'win32') return 'setup-windows.ps1';
  return platform === 'darwin' ? './setup-macos.sh' : './setup-linux.sh';
}

function trayIconName(platform = process.platform) {
  return platform === 'darwin' ? 'trayTemplate.png' : 'tray.png';
}

function asksMediaAccess(platform = process.platform) {
  return platform === 'darwin';
}

function usesLoginItems(platform = process.platform) {
  return platform !== 'linux';
}

function endsProgramsUnasked(platform = process.platform) {
  return platform === 'win32';
}

module.exports = { endsProgramsUnasked, pythonExecutable, requirementsName, setupCommand, usesLoginItems, trayIconName, asksMediaAccess };
