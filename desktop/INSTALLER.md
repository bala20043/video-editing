# FrameLab Windows installer

## Build prerequisites

- Windows 10 or 11, 64-bit.
- Node.js 20 or newer and npm.
- A working Python interpreter for the build host. The build script creates an isolated `.packaging-venv`; it does not modify the repository's existing `.venv`.
- `workspace/motion-educator` with its production Node dependencies installed.
- Playwright Chromium already installed from the official Playwright CLI. Runtime staging does not fetch executables.
- FFmpeg and FFprobe on the build machine for runtime verification. They are external prerequisites and are not redistributed by this project.

## Build

From `desktop/` run:

```powershell
npm.cmd install
npm.cmd run build:installer
```

The installer is written to `release/FrameLab-Setup-0.8.0.exe`. The staging script packages the existing frontend, a PyInstaller backend, Motion Educator runtime files, and the matching Playwright Chromium headless shell used for AI rendering. It leaves the development Python environment and Motion Educator source tree unchanged.

To use alternate installed paths:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/stage-runtime.ps1 -Python C:\Python312\python.exe -MotionRoot D:\MotionEducator -BrowserCache D:\Playwright
```

## Install and uninstall

Run the installer, choose the per-user installation folder, and finish setup. The installer creates a Start Menu shortcut and a desktop shortcut. FrameLab stores projects, imported media, exports, and settings under the current Windows user's application data directory. Uninstall from **Settings > Apps > Installed apps**. Uninstall removes application files and shortcuts while preserving user data.

The installer is not code-signed in this project. Windows SmartScreen may show an unknown-publisher prompt until a signing certificate is configured.

## Runtime dependencies and licensing

FrameLab's Python application runtime is built into the package. Motion Educator's Node packages and the Playwright browser are staged with the installer. The installer also includes Noto Sans Tamil Regular under the SIL Open Font License 1.1. It was taken from the official Noto Fonts release archive `NotoSansTamil-v2.004.zip` at `https://github.com/notofonts/tamil/releases/download/NotoSansTamil-v2.004/NotoSansTamil-v2.004.zip` (SHA-256 `F8284E0F200A7F29A439B4EC88280D864B2B31F8479111C5B658BA6DA38B3005`). Its OFL text is in `resources/fonts/OFL.txt`.

FFmpeg and FFprobe are detected at launch and must be installed separately or supplied through `FRAMELAB_FFMPEG_PATH` and `FRAMELAB_FFPROBE_PATH`. No FFmpeg binary is bundled because the repository does not contain a verified redistributable Windows build or its corresponding notices.

## Updating

New installer versions use the same per-user application-data location. Normal upgrades do not remove project data. Uninstall preserves data unless the user removes it separately.
