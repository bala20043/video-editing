'use strict';

const { contextBridge } = require('electron');

const apiArgument = process.argv.find((arg) => arg.startsWith('--framelab-api-base='));
if (!apiArgument) throw new Error('FrameLab API URL was not supplied by the desktop main process.');

const apiBase = apiArgument.slice('--framelab-api-base='.length);
const parsed = new URL(apiBase);
if (parsed.protocol !== 'http:' || !['127.0.0.1', 'localhost'].includes(parsed.hostname)) {
  throw new Error('FrameLab desktop API must use a local HTTP address.');
}

contextBridge.exposeInMainWorld('FRAMELAB_API_BASE', parsed.origin);
