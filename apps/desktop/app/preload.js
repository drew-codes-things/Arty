const { contextBridge, ipcRenderer } = require('electron');

// The little the window needs from Electron; everything else goes to the local service over HTTP.
contextBridge.exposeInMainWorld('arty', {
  hide: () => ipcRenderer.send('hide'),
  show: () => ipcRenderer.send('show'),
  // Read fresh each time: the local service makes a new token whenever it restarts.
  token: () => ipcRenderer.sendSync('token'),
  onListen: (callback) => ipcRenderer.on('listen', () => callback()),
  onLook: (callback) => ipcRenderer.on('look', () => callback()),
  onExplain: (callback) => ipcRenderer.on('explain', (_event, copied) => callback(copied)),
  onTransparency: (callback) => ipcRenderer.on('transparency', (_event, solidity) => callback(solidity)),
  onConnect: (callback) => ipcRenderer.on('connect', () => callback()),
  onPhoneCode: (callback) => ipcRenderer.on('phone-code', () => callback()),
  onChromeSites: (callback) => ipcRenderer.on('chrome-sites', () => callback()),
  onStarfireLink: (callback) => ipcRenderer.on('starfire-link', () => callback()),
  onWakeWords: (callback) => ipcRenderer.on('wake-words', () => callback()),
  onWatchSettings: (callback) => ipcRenderer.on('watch-settings', () => callback()),
  onOwnPc: (callback) => ipcRenderer.on('own-pc', () => callback()),
  onArtySettings: (callback) => ipcRenderer.on('arty-settings', () => callback()),
  onCheckIns: (callback) => ipcRenderer.on('check-ins', () => callback()),
  onScreenLocked: (callback) => ipcRenderer.on('screen-locked', () => callback()),
  onUpdateNotice: (callback) => ipcRenderer.on('update-notice', (_event, notice) => callback(notice)),
  openReleasePage: () => ipcRenderer.send('update-open'),
  openPage: (address) => ipcRenderer.send('open-page', address),
  dismissUpdate: (version) => ipcRenderer.send('update-dismiss', version),
});
