'use strict';

const { contextBridge } = require('electron');

contextBridge.exposeInMainWorld('ArtyBoxDesktop', Object.freeze({ desktop: true }));
