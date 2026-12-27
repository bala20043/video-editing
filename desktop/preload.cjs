const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("framelabDesktop", {
  isDesktop: true,
  platform: process.platform,
  getAppInfo: () => ipcRenderer.invoke("framelab:get-app-info"),
});

