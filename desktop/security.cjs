'use strict';

function browserWindowOptions(preloadPath) {
  return {
    width: 1440,
    height: 960,
    minWidth: 980,
    minHeight: 680,
    show: true,
    backgroundColor: '#111412',
    autoHideMenuBar: true,
    webPreferences: {
      preload: preloadPath,
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      webSecurity: true,
    },
  };
}

function isTrustedNavigation(candidate, trustedOrigin) {
  try {
    const url = new URL(candidate);
    return url.origin === trustedOrigin && (url.protocol === 'http:' || url.protocol === 'https:');
  } catch {
    return false;
  }
}

const CONTENT_SECURITY_POLICY = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
  "img-src 'self' data: blob:",
  "media-src 'self' blob:",
  "connect-src 'self'",
  "font-src 'self' data: https://fonts.gstatic.com",
  "object-src 'none'",
  "base-uri 'self'",
  "frame-ancestors 'none'",
].join('; ');

module.exports = { browserWindowOptions, isTrustedNavigation, CONTENT_SECURITY_POLICY };
