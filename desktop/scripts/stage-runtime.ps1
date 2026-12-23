param(
  [string]$Python = "",
  [string]$BuildVenv = "",
  [string]$MotionRoot = "",
  [string]$BrowserCache = ""
)

$ErrorActionPreference = 'Stop'
$desktopRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$projectRoot = (Resolve-Path (Join-Path $desktopRoot '..')).Path
$stageRoot = Join-Path $desktopRoot 'build-runtime'
$backendStage = Join-Path $stageRoot 'backend'
$motionStage = Join-Path $stageRoot 'motion-educator'

function Test-PythonExecutable([string]$Candidate) {
  if ([string]::IsNullOrWhiteSpace($Candidate) -or -not (Test-Path -LiteralPath $Candidate -PathType Leaf)) { return $false }
  try {
    & $Candidate -c 'import sys' 2>$null
    return ($LASTEXITCODE -eq 0)
  } catch {
    return $false
  }
}

if ([string]::IsNullOrWhiteSpace($Python)) {
  $pythonCandidates = [System.Collections.Generic.List[string]]::new()
  $pythonCandidates.Add((Join-Path $projectRoot '.venv\Scripts\python.exe'))
  foreach ($registryRoot in @(
    'HKCU:\SOFTWARE\Python\PythonCore',
    'HKLM:\SOFTWARE\Python\PythonCore',
    'HKLM:\SOFTWARE\WOW6432Node\Python\PythonCore'
  )) {
    Get-ChildItem -LiteralPath $registryRoot -ErrorAction SilentlyContinue | ForEach-Object {
      $installKey = Join-Path $_.PSPath 'InstallPath'
      $install = Get-ItemProperty -LiteralPath $installKey -ErrorAction SilentlyContinue
      if ($install.ExecutablePath) { $pythonCandidates.Add([string]$install.ExecutablePath) }
      elseif ($install.'(default)') { $pythonCandidates.Add((Join-Path ([string]$install.'(default)') 'python.exe')) }
    }
  }
  foreach ($commandName in @('py.exe','python.exe')) {
    $command = Get-Command $commandName -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command -and $command.Source) { $pythonCandidates.Add($command.Source) }
  }
  $Python = $pythonCandidates | Select-Object -Unique | Where-Object { Test-PythonExecutable $_ } | Select-Object -First 1
}
if (-not (Test-PythonExecutable $Python)) {
  throw "A working Windows Python interpreter was not found. Install Python 3.12+ or pass -Python with a working interpreter path. Existing virtual environments were left untouched."
}
if ([string]::IsNullOrWhiteSpace($MotionRoot)) {
  $MotionRoot = Join-Path $projectRoot 'workspace\motion-educator'
}
if (-not (Test-Path -LiteralPath (Join-Path $MotionRoot 'kit\tools\render.mjs') -PathType Leaf)) {
  throw "Motion Educator render runtime was not found under '$MotionRoot'."
}

New-Item -ItemType Directory -Path $stageRoot,$backendStage,$motionStage -Force | Out-Null
$frontendStage = Join-Path $stageRoot 'frontend'
New-Item -ItemType Directory -Path $frontendStage -Force | Out-Null
foreach ($name in @('index.html','styles.css','app.js','multitrack.js','auto_edit.js','assistant.js')) {
  Copy-Item -LiteralPath (Join-Path $projectRoot $name) -Destination (Join-Path $frontendStage $name) -Force
}

# Build the backend in an isolated virtual environment so the existing project .venv is untouched.
$buildVenv = if ([string]::IsNullOrWhiteSpace($BuildVenv)) {
  Join-Path $desktopRoot '.packaging-venv'
} elseif ([System.IO.Path]::IsPathRooted($BuildVenv)) {
  $BuildVenv
} else {
  Join-Path $desktopRoot $BuildVenv
}
$buildPython = Join-Path $buildVenv 'Scripts\python.exe'
if (Test-Path -LiteralPath $buildPython -PathType Leaf) {
  if (-not (Test-PythonExecutable $buildPython)) {
    if (-not [string]::IsNullOrWhiteSpace($BuildVenv)) {
      throw "The specified packaging Python environment at '$buildVenv' exists but does not run; it was left untouched. Pass -BuildVenv with a new environment path."
    }
    $buildVenv = Join-Path $desktopRoot '.packaging-venv-rebuilt'
    $buildPython = Join-Path $buildVenv 'Scripts\python.exe'
    if ((Test-Path -LiteralPath $buildPython -PathType Leaf) -and -not (Test-PythonExecutable $buildPython)) {
      throw "The fallback packaging environment at '$buildVenv' exists but does not run; it was left untouched. Pass -BuildVenv with a new environment path."
    }
  }
}
if (-not (Test-Path -LiteralPath $buildPython -PathType Leaf)) {
  & $Python -m venv $buildVenv
  if ($LASTEXITCODE -ne 0) { throw "Could not create the isolated packaging Python environment (exit $LASTEXITCODE)." }
}
if (-not (Test-PythonExecutable $buildPython)) {
  throw "The packaging Python environment at '$buildVenv' did not start after creation; it was left in place for inspection."
}
& $buildPython -m pip install --disable-pip-version-check -r (Join-Path $projectRoot 'backend\requirements.txt') numpy Pillow scipy soundfile librosa pyinstaller
if ($LASTEXITCODE -ne 0) { throw "Installing backend packaging requirements failed (exit $LASTEXITCODE)." }

$backendDist = Join-Path $desktopRoot 'backend-dist'
$backendWork = Join-Path $desktopRoot 'backend-work'
& $buildPython -m PyInstaller --noconfirm --onedir --name FrameLabBackend `
  --distpath $backendDist --workpath $backendWork --specpath $desktopRoot `
  --paths (Join-Path $projectRoot 'backend') `
  --collect-all fastapi --collect-all uvicorn --collect-all edge_tts `
  --collect-all httpx --collect-all supabase --collect-all pydantic_settings `
  --collect-all PIL `
  (Join-Path $projectRoot 'backend\desktop_entry.py')
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed (exit $LASTEXITCODE)." }
Get-ChildItem -LiteralPath (Join-Path $backendDist 'FrameLabBackend') -Force | Copy-Item -Destination $backendStage -Recurse -Force

foreach ($name in @('kit','templates')) {
  Copy-Item -LiteralPath (Join-Path $MotionRoot $name) -Destination (Join-Path $motionStage $name) -Recurse -Force
}
 $unusedNodeModules = Join-Path $motionStage 'node_modules'
if (Test-Path -LiteralPath $unusedNodeModules) {
  $motionStageFull = [System.IO.Path]::GetFullPath($motionStage).TrimEnd('\') + '\'
  $unusedNodeModulesFull = [System.IO.Path]::GetFullPath($unusedNodeModules)
  if (-not $unusedNodeModulesFull.StartsWith($motionStageFull, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to clear a Motion Educator staging path outside '$motionStageFull'."
  }
  Remove-Item -LiteralPath $unusedNodeModulesFull -Recurse -Force
}

# Electron Builder excludes node_modules names even when supplied as extraResources.
# Copy only Motion Educator production packages into a differently named resource
# directory. Runtime code exposes it through NODE_PATH and a user-data junction.
$modulesStage = Join-Path $stageRoot 'motion-modules'
if (Test-Path -LiteralPath $modulesStage) {
  $stageRootFull = [System.IO.Path]::GetFullPath($stageRoot).TrimEnd('\') + '\'
  $modulesStageFull = [System.IO.Path]::GetFullPath($modulesStage)
  if (-not $modulesStageFull.StartsWith($stageRootFull, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to clear Motion Educator package staging outside '$stageRootFull'."
  }
  Remove-Item -LiteralPath $modulesStageFull -Recurse -Force
}
New-Item -ItemType Directory -Path $modulesStage -Force | Out-Null
$sourceModules = Join-Path $MotionRoot 'node_modules'
foreach ($name in @('gsap','three','playwright','playwright-core','property-graph','@fontsource','@fontsource-variable','@gltf-transform')) {
  $source = Join-Path $sourceModules $name
  if (-not (Test-Path -LiteralPath $source -PathType Container)) { throw "Motion Educator production package is missing: $source" }
  Copy-Item -LiteralPath $source -Destination (Join-Path $modulesStage $name) -Recurse -Force
}

# Playwright does not bundle Chromium in npm. Stage a browser that has already been
# installed from the official Playwright distribution; never download executables here.
if ([string]::IsNullOrWhiteSpace($BrowserCache)) {
  if (-not [string]::IsNullOrWhiteSpace($env:PLAYWRIGHT_BROWSERS_PATH)) {
    $BrowserCache = $env:PLAYWRIGHT_BROWSERS_PATH
  } else {
    $BrowserCache = Join-Path $env:LOCALAPPDATA 'ms-playwright'
  }
}
$browserManifestPath = Join-Path $MotionRoot 'node_modules\playwright-core\browsers.json'
if (-not (Test-Path -LiteralPath $browserManifestPath -PathType Leaf)) { throw "Playwright browser metadata is missing: $browserManifestPath" }
$browserManifest = Get-Content -LiteralPath $browserManifestPath -Raw | ConvertFrom-Json
$chromiumInfo = $browserManifest.browsers | Where-Object name -eq 'chromium-headless-shell' | Select-Object -First 1
if (-not $chromiumInfo) { throw 'The installed Playwright version does not declare its Chromium headless shell.' }
$chromium = Get-Item -LiteralPath (Join-Path $BrowserCache "chromium_headless_shell-$($chromiumInfo.revision)") -ErrorAction SilentlyContinue
if (-not $chromium) { throw "Playwright Chromium headless shell revision $($chromiumInfo.revision) was not found in '$BrowserCache'. Install the browser matching this project's Playwright version with the official Playwright CLI, then rerun staging." }
$browserStage = Join-Path $stageRoot 'playwright-browsers'
if (Test-Path -LiteralPath $browserStage) {
  $stageRootFull = [System.IO.Path]::GetFullPath($stageRoot).TrimEnd('\') + '\'
  $browserStageFull = [System.IO.Path]::GetFullPath($browserStage)
  if (-not $browserStageFull.StartsWith($stageRootFull, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to clear a Playwright staging directory outside '$stageRootFull'."
  }
  Remove-Item -LiteralPath $browserStageFull -Recurse -Force
}
New-Item -ItemType Directory -Path $browserStage -Force | Out-Null
$chromiumDestination = Join-Path $browserStage $chromium.Name
New-Item -ItemType Directory -Path $chromiumDestination -Force | Out-Null
Get-ChildItem -LiteralPath $chromium.FullName -Force | Copy-Item -Destination $chromiumDestination -Recurse -Force

Write-Host "Runtime staged under $stageRoot"
Write-Host "Backend: $backendStage"
Write-Host "Motion Educator: $motionStage"
Write-Host "Playwright headless Chromium: $($chromium.Name)"
