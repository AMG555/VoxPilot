# VoxPilot one-click installer for Windows PowerShell.
#
# From a checkout (double-click "Install VoxPilot.bat" or run):
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1
#
# From the internet (downloads VoxPilot main into %LOCALAPPDATA%\Programs\VoxPilot):
#   irm https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/install.ps1 | iex
#
# Options:
#   -Minimal        Skip optional speech runtime packages (faster-whisper, kokoro, piper, edge-tts)
#   -SkipFrontend   Reuse an existing frontend\dist build (no Node.js needed)
#   -NoShortcuts    Do not create Desktop / Start Menu shortcuts
#   -NoLaunch       Install only; do not start VoxPilot afterwards
#   -InstallDir DIR Target folder for the remote download mode
#
# This installer never downloads speech model weights. Model weights are
# installed explicitly later from Settings -> Engines in the VoxPilot UI.

param(
    [switch]$Minimal,
    [switch]$SkipFrontend,
    [switch]$NoShortcuts,
    [switch]$NoLaunch,
    [string]$InstallDir = ""
)

$ErrorActionPreference = "Stop"
$Repo = "AMG555/VoxPilot"

function Write-Step([string]$Message) {
    Write-Host "[VoxPilot] $Message" -ForegroundColor Cyan
}

function Write-Ok([string]$Message) {
    Write-Host "[VoxPilot] $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "[VoxPilot] $Message" -ForegroundColor Yellow
}

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$Exe,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [switch]$Quiet
    )
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $lines = @()
    $code = 0
    try {
        if ($Quiet) {
            $lines = & $Exe @Arguments 2>&1 | ForEach-Object { $_.ToString() }
            $code = $LASTEXITCODE
        } else {
            & $Exe @Arguments
            $code = $LASTEXITCODE
        }
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($code -ne 0) {
        $tail = ""
        if ($Quiet -and $lines.Count -gt 0) {
            $tail = "`n" + (($lines | Select-Object -Last 15) -join "`n")
        }
        throw "Command failed with exit code ${code}: $Exe $($Arguments -join ' ')$tail"
    }
}

function Get-CommandPath($Command) {
    if ($null -eq $Command) { return $null }
    if ($Command.Path) { return [string]$Command.Path }
    if ($Command.Source) { return [string]$Command.Source }
    return $null
}

function Resolve-Python {
    $candidates = @()
    $pyLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
    if (-not $pyLauncher) { $pyLauncher = Get-Command py -ErrorAction SilentlyContinue }
    $pyPath = Get-CommandPath $pyLauncher
    if ($pyPath) {
        $candidates += @{ Exe = $pyPath; Prefix = "-3" }
    }
    foreach ($name in @("python.exe", "python", "python3.exe", "python3")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) {
            $path = Get-CommandPath $cmd
            if ($path -and -not ($candidates | Where-Object { $_.Exe -eq $path })) {
                $candidates += @{ Exe = $path; Prefix = "" }
            }
        }
    }
    foreach ($cand in $candidates) {
        $probeArgs = @()
        if ($cand.Prefix) { $probeArgs += $cand.Prefix }
        $probeArgs += @("-c", "import sys; print(sys.version_info[0] * 100 + sys.version_info[1])")
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        $out = @()
        $exitCode = 1
        try {
            $out = & $cand.Exe @probeArgs 2>$null
            $exitCode = $LASTEXITCODE
        } catch {
            $exitCode = 1
        } finally {
            $ErrorActionPreference = $prev
        }
        if ($exitCode -eq 0) {
            $text = ($out | Out-String).Trim()
            $verNum = 0
            if ([int]::TryParse($text, [ref]$verNum) -and $verNum -ge 311) {
                return [pscustomobject]@{
                    Exe = [string]$cand.Exe
                    Prefix = [string]$cand.Prefix
                    Version = $verNum
                }
            }
        }
    }
    return $null
}

function Resolve-NodeMajor {
    $cmd = Get-Command node.exe -ErrorAction SilentlyContinue
    if (-not $cmd) { $cmd = Get-Command node -ErrorAction SilentlyContinue }
    $path = Get-CommandPath $cmd
    if (-not $path) { return 0 }
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $version = (& $path --version 2>$null | Out-String).Trim()
    } catch {
        return 0
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($version -match '^v?(\d+)\.') {
        return [int]$Matches[1]
    }
    return 0
}

function Resolve-Npm {
    $cmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $cmd) { $cmd = Get-Command npm -ErrorAction SilentlyContinue }
    return Get-CommandPath $cmd
}

function Resolve-RepoRoot {
    $scriptDir = $null
    if ($PSScriptRoot) {
        $scriptDir = $PSScriptRoot
    }
    if ($scriptDir) {
        $candidate = Split-Path -Parent $scriptDir
        if (Test-Path (Join-Path $candidate "backend\pyproject.toml")) {
            Write-Step "Using local VoxPilot folder: $candidate"
            return $candidate
        }
    }

    # Remote / piped mode: download (or refresh) VoxPilot main from GitHub.
    $target = $InstallDir
    if (-not $target) { $target = $env:VOXPILOT_INSTALL_DIR }
    if (-not $target) { $target = Join-Path $env:LOCALAPPDATA "Programs\VoxPilot" }
    $target = [System.IO.Path]::GetFullPath($target)
    New-Item -ItemType Directory -Force -Path $target | Out-Null

    $git = Get-Command git.exe -ErrorAction SilentlyContinue
    if (-not $git) { $git = Get-Command git -ErrorAction SilentlyContinue }
    $gitPath = Get-CommandPath $git
    if ($gitPath -and (Test-Path (Join-Path $target ".git"))) {
        Write-Step "Updating VoxPilot in $target ..."
        Invoke-Native $gitPath @("-C", $target, "pull", "--ff-only")
        return $target
    }

    $zipUrl = "https://github.com/$Repo/archive/refs/heads/main.zip"
    $tempRoot = Join-Path $env:TEMP ("voxpilot-install-" + [Guid]::NewGuid().ToString("N"))
    $zipPath = Join-Path $tempRoot "voxpilot.zip"
    $extractDir = Join-Path $tempRoot "extract"
    try {
        New-Item -ItemType Directory -Force -Path $extractDir | Out-Null
        Write-Step "Downloading VoxPilot from GitHub ($Repo main) ..."
        try {
            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        } catch {
            # Older/newer .NET runtimes may not need or allow this.
        }
        Invoke-WebRequest -UseBasicParsing -Uri $zipUrl -OutFile $zipPath
        Expand-Archive -Path $zipPath -DestinationPath $extractDir -Force
        $src = Join-Path $extractDir "VoxPilot-main"
        if (-not (Test-Path (Join-Path $src "backend\pyproject.toml"))) {
            throw "Downloaded archive did not contain the expected VoxPilot source tree."
        }
        Write-Step "Installing source files into $target ..."
        Get-ChildItem -Path $src | ForEach-Object {
            Copy-Item -Path $_.FullName -Destination $target -Recurse -Force
        }
    } catch {
        throw "Could not download VoxPilot from GitHub: $($_.Exception.Message). Check your internet connection and try again."
    } finally {
        Remove-Item -Path $tempRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
    return $target
}

$Root = Resolve-RepoRoot
if (-not (Test-Path (Join-Path $Root "backend\pyproject.toml"))) {
    throw "backend\pyproject.toml not found under $Root. Run this installer from a VoxPilot checkout or use the remote one-liner."
}

# 1. Configuration file (.env) - never overwrite an existing one.
$EnvFile = Join-Path $Root ".env"
$EnvExample = Join-Path $Root ".env.example"
if (-not (Test-Path $EnvFile) -and (Test-Path $EnvExample)) {
    Copy-Item -Path $EnvExample -Destination $EnvFile
    Write-Ok "Created .env from .env.example (edit it later to add an LLM API key or point at Ollama)."
}
if (-not (Test-Path $EnvFile)) {
    throw ".env.example is missing under $Root; cannot create .env."
}

# 2. Check Python 3.11+.
Write-Step "Checking Python (3.11+ required) ..."
$pyInfo = Resolve-Python
if ($null -eq $pyInfo) {
    throw "Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this installer again."
}
Write-Ok ("Found Python {0}.{1}" -f [int]($pyInfo.Version / 100), ($pyInfo.Version % 100))

$VenvDir = Join-Path $Root "backend\.venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Write-Step "Creating Python virtual environment in backend\.venv ..."
    $venvArgs = @()
    if ($pyInfo.Prefix) { $venvArgs += $pyInfo.Prefix }
    $venvArgs += @("-m", "venv", $VenvDir)
    try {
        Invoke-Native $pyInfo.Exe $venvArgs
    } catch {
        throw "Could not create the Python virtual environment: $($_.Exception.Message)"
    }
    if (-not (Test-Path $VenvPy)) {
        throw "Python virtual environment was created but $VenvPy is missing."
    }
} else {
    Write-Step "Reusing existing Python virtual environment (backend\.venv)."
}

# 3. Install backend dependencies (base + lightweight CPU speech runtime packages).
$BackendPath = Join-Path $Root "backend"
if ($Minimal) {
    Write-Step "Installing VoxPilot backend (minimal: core packages only) ..."
    Invoke-Native $VenvPy @("-m", "pip", "install", "--disable-pip-version-check", "-e", $BackendPath)
} else {
    Write-Step "Installing VoxPilot backend with local speech runtime packages ..."
    Write-Host "           (faster-whisper, onnxruntime, kokoro-onnx, piper-tts, edge-tts, soundfile)."
    Write-Host "           No model weights are downloaded by this installer."
    $withExtras = "$($BackendPath)[speech,edge]"
    try {
        Invoke-Native $VenvPy @("-m", "pip", "install", "--disable-pip-version-check", "-e", $withExtras)
    } catch {
        Write-Warn "Optional speech runtime packages could not be installed: $($_.Exception.Message)"
        Write-Warn "Continuing with core backend packages only."
        Write-Warn "You can retry the speech packages later with: `"$VenvPy`" -m pip install -e `"$withExtras`""
        Invoke-Native $VenvPy @("-m", "pip", "install", "--disable-pip-version-check", "-e", $BackendPath)
    }
}

# 4. Build the production web UI (unless skipped or unavailable with an existing build).
$FrontendDir = Join-Path $Root "frontend"
$DistIndex = Join-Path $FrontendDir "dist\index.html"
if ($SkipFrontend) {
    if (-not (Test-Path $DistIndex)) {
        throw "-SkipFrontend was given but frontend\dist\index.html does not exist. Run the installer without -SkipFrontend."
    }
    Write-Step "Keeping existing frontend build (frontend\dist)."
} else {
    $nodeMajor = Resolve-NodeMajor
    $npmPath = Resolve-Npm
    if ($nodeMajor -ge 18 -and $npmPath) {
        Write-Step "Building the web UI with Node.js v$nodeMajor ..."
        Push-Location $FrontendDir
        try {
            if (Test-Path (Join-Path $FrontendDir "package-lock.json")) {
                Invoke-Native $npmPath @("ci", "--no-audit", "--no-fund")
            } else {
                Invoke-Native $npmPath @("install", "--no-audit", "--no-fund")
            }
            Invoke-Native $npmPath @("run", "build")
        } finally {
            Pop-Location
        }
        if (-not (Test-Path $DistIndex)) {
            throw "The web UI build finished but frontend\dist\index.html is missing."
        }
        Write-Ok "Built production web UI."
    } elseif (Test-Path $DistIndex) {
        Write-Warn "Node.js 18+ was not found; reusing the existing frontend\dist build."
    } else {
        throw "Node.js 18 or newer is required to build the web UI (frontend\dist is missing). Install it from https://nodejs.org/ (LTS), then run this installer again."
    }
}

# 5. Optional shortcuts.
if (-not $NoShortcuts) {
    $StartBat = Join-Path $Root "Start VoxPilot.bat"
    if (Test-Path $StartBat) {
        try {
            $ws = New-Object -ComObject WScript.Shell
            $desktop = [Environment]::GetFolderPath("Desktop")
            $programs = [Environment]::GetFolderPath("Programs")
            $links = @(
                (Join-Path $desktop "VoxPilot.lnk"),
                (Join-Path $programs "VoxPilot.lnk")
            )
            foreach ($lnkPath in $links) {
                $shortcut = $ws.CreateShortcut($lnkPath)
                $shortcut.TargetPath = $StartBat
                $shortcut.WorkingDirectory = $Root
                $shortcut.Description = "VoxPilot - experimental self-hosted voice companion"
                $shortcut.Save()
            }
            Write-Ok "Created Desktop and Start Menu shortcuts named VoxPilot."
        } catch {
            Write-Warn "Could not create shortcuts: $($_.Exception.Message)"
            Write-Warn "You can still launch VoxPilot by double-clicking Start VoxPilot.bat."
        }
    }
}

Write-Ok "VoxPilot is installed."

if ($NoLaunch) {
    Write-Host "[VoxPilot] Start it later with Start VoxPilot.bat (or the VoxPilot shortcut)." -ForegroundColor White
} else {
    Write-Step "Starting VoxPilot (first launch can take a few seconds) ..."
    & (Join-Path $Root "scripts\start.ps1")
}
