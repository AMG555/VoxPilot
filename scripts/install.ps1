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
#   -InstallPrereqs Try to install missing Python 3.11+ or Node.js 18+ with winget
#   -NoPrompt       Never ask before installing prerequisites (fail with manual instructions)
#
# When Python or Node.js is missing in an interactive console, the installer asks
# before using winget (needs network and may need elevation). Pass -InstallPrereqs
# to opt in up front or -NoPrompt for unattended runs.
#
# This installer never downloads speech model weights. Model weights are
# installed explicitly later from Settings -> Engines in the VoxPilot UI.

param(
    [switch]$Minimal,
    [switch]$SkipFrontend,
    [switch]$NoShortcuts,
    [switch]$NoLaunch,
    [switch]$InstallPrereqs,
    [switch]$NoPrompt,
    [string]$InstallDir = ""
)

$ErrorActionPreference = "Stop"
$Repo = "AMG555/VoxPilot"
$script:RemoteInstall = $false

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

function Refresh-ProcessPath {
    $parts = @()
    foreach ($chunk in @(
        [Environment]::GetEnvironmentVariable("Path", "Machine"),
        [Environment]::GetEnvironmentVariable("Path", "User"),
        $env:PATH
    )) {
        if (-not $chunk) { continue }
        foreach ($part in ($chunk -split ';')) {
            $trimmed = $part.Trim()
            if ($trimmed -and ($parts -notcontains $trimmed)) { $parts += $trimmed }
        }
    }
    $pf86 = [Environment]::GetEnvironmentVariable("ProgramFiles(x86)")
    $extras = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Launcher"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python313"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311"),
        (Join-Path $env:ProgramFiles "Python313"),
        (Join-Path $env:ProgramFiles "Python312"),
        (Join-Path $env:ProgramFiles "Python311"),
        (Join-Path $env:ProgramFiles "nodejs")
    )
    if ($pf86) {
        $extras += @(
            (Join-Path $pf86 "Python313"),
            (Join-Path $pf86 "Python312"),
            (Join-Path $pf86 "Python311"),
            (Join-Path $pf86 "nodejs")
        )
    }
    foreach ($extra in $extras) {
        if (-not $extra) { continue }
        if ((Test-Path -LiteralPath $extra) -and ($parts -notcontains $extra)) {
            $parts = @($extra) + $parts
        }
    }
    $env:PATH = ($parts -join ';')
}

function Get-WingetPath {
    foreach ($name in @("winget.exe", "winget")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        $path = Get-CommandPath $cmd
        if ($path) { return $path }
    }
    return $null
}

function Install-WingetPackage([string]$Id, [string]$Label) {
    $winget = Get-WingetPath
    if (-not $winget) {
        Write-Warn "winget is not available on this PC, so $Label cannot be installed automatically."
        return $false
    }
    Write-Step "Installing $Label with winget ($Id) ..."
    try {
        Invoke-Native $winget @(
            "install", "--id", $Id, "-e", "--source", "winget",
            "--accept-package-agreements", "--accept-source-agreements"
        )
    } catch {
        Write-Warn "Automatic install of $Label failed: $($_.Exception.Message)"
        return $false
    }
    Refresh-ProcessPath
    return $true
}

function Confirm-AutoInstall([string]$Label) {
    if ($InstallPrereqs) { return $true }
    if ($NoPrompt -or $env:CI) { return $false }
    if (-not [Environment]::UserInteractive) { return $false }
    if ($Host.Name -ne "ConsoleHost") { return $false }
    try {
        $answer = Read-Host "[VoxPilot] $Label is required. Try to install it automatically with winget now? [Y/n]"
    } catch {
        return $false
    }
    if ($null -eq $answer) { return $false }
    $trimmed = ([string]$answer).Trim()
    return ($trimmed -eq "" -or $trimmed -match '^(?i)y(es)?$')
}

function Resolve-Python {
    $rawCandidates = @()
    $pyLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
    if (-not $pyLauncher) { $pyLauncher = Get-Command py -ErrorAction SilentlyContinue }
    $pyPath = Get-CommandPath $pyLauncher
    if (-not $pyPath) {
        $fallbackLauncher = Join-Path $env:LOCALAPPDATA "Programs\Python\Launcher\py.exe"
        if (Test-Path -LiteralPath $fallbackLauncher) { $pyPath = $fallbackLauncher }
    }
    if ($pyPath) {
        $rawCandidates += @{ Exe = $pyPath; Prefix = "-3" }
    }
    foreach ($name in @("python.exe", "python", "python3.exe", "python3")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) {
            $path = Get-CommandPath $cmd
            if ($path) {
                $rawCandidates += @{ Exe = $path; Prefix = "" }
            }
        }
    }
    $patterns = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python3*\python.exe"),
        (Join-Path $env:ProgramFiles "Python3*\python.exe")
    )
    $pf86 = [Environment]::GetEnvironmentVariable("ProgramFiles(x86)")
    if ($pf86) {
        $patterns += (Join-Path $pf86 "Python3*\python.exe")
    }
    foreach ($pattern in $patterns) {
        $found = @(Get-ChildItem -Path $pattern -ErrorAction SilentlyContinue | Sort-Object FullName -Descending)
        foreach ($item in $found) {
            $rawCandidates += @{ Exe = [string]$item.FullName; Prefix = "" }
        }
    }

    $seen = @{}
    foreach ($cand in $rawCandidates) {
        $key = ([string]$cand.Exe).ToLowerInvariant()
        if ($seen.ContainsKey($key)) { continue }
        $seen[$key] = $true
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

function Resolve-NodePath {
    $raw = @()
    foreach ($name in @("node.exe", "node")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        $path = Get-CommandPath $cmd
        if ($path) { $raw += $path }
    }
    $pf86 = [Environment]::GetEnvironmentVariable("ProgramFiles(x86)")
    $known = @(
        (Join-Path $env:ProgramFiles "nodejs\node.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\nodejs\node.exe")
    )
    if ($pf86) {
        $known += (Join-Path $pf86 "nodejs\node.exe")
    }
    foreach ($path in $known) {
        if ($path -and (Test-Path -LiteralPath $path)) { $raw += $path }
    }
    $seen = @{}
    foreach ($path in $raw) {
        if (-not $path) { continue }
        $key = ([string]$path).ToLowerInvariant()
        if ($seen.ContainsKey($key)) { continue }
        $seen[$key] = $true
        return [string]$path
    }
    return $null
}

function Resolve-NodeMajor {
    $path = Resolve-NodePath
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
    $path = Get-CommandPath $cmd
    if ($path) { return $path }
    $nodePath = Resolve-NodePath
    if ($nodePath) {
        $nodeDir = Split-Path -Parent $nodePath
        foreach ($name in @("npm.cmd", "npm")) {
            $candidate = Join-Path $nodeDir $name
            if (Test-Path -LiteralPath $candidate) { return $candidate }
        }
    }
    return $null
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
            $script:RemoteInstall = $false
            return $candidate
        }
    }

    # Remote / piped mode: download (or refresh) VoxPilot main from GitHub.
    $script:RemoteInstall = $true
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
        Get-ChildItem -Path $src -Force | ForEach-Object {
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
if ($script:RemoteInstall) {
    New-Item -ItemType File -Force -Path (Join-Path $Root ".voxpilot-remote-install") | Out-Null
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

# 2. Check Python 3.11+ (offer a winget install when missing).
Write-Step "Checking Python (3.11+ required) ..."
Refresh-ProcessPath
$pyInfo = Resolve-Python
$pythonInstallAttempted = $false
if ($null -eq $pyInfo) {
    $pythonWinget = "winget install -e --id Python.Python.3.13 --source winget --accept-package-agreements --accept-source-agreements"
    if (Confirm-AutoInstall "Python 3.11+") {
        $pythonInstallAttempted = $true
        if (Install-WingetPackage "Python.Python.3.13" "Python 3.13") {
            $pyInfo = Resolve-Python
        }
    }
    if ($null -eq $pyInfo) {
        if ($pythonInstallAttempted) {
            throw "Python 3.11 or newer is still not available after the automatic install attempt. Close and reopen PowerShell, then run this installer again, or install it manually from https://www.python.org/downloads/ (tick 'Add python.exe to PATH')."
        }
        if ($InstallPrereqs -or $NoPrompt -or $env:CI -or -not [Environment]::UserInteractive) {
            throw "Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), or run: $pythonWinget. Close and reopen PowerShell after installing, then run this installer again."
        }
        throw "Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), re-run this installer and answer Y to the winget prompt, or run: $pythonWinget"
    }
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
    $hasExistingDist = Test-Path $DistIndex
    if (($nodeMajor -lt 18 -or -not $npmPath) -and -not $hasExistingDist) {
        $nodeWinget = "winget install -e --id OpenJS.NodeJS.LTS --source winget --accept-package-agreements --accept-source-agreements"
        if (Confirm-AutoInstall "Node.js 18+") {
            if (Install-WingetPackage "OpenJS.NodeJS.LTS" "Node.js LTS") {
                $nodeMajor = Resolve-NodeMajor
                $npmPath = Resolve-Npm
            }
        }
    }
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
    } elseif ($hasExistingDist) {
        Write-Warn "Node.js 18+ was not found; reusing the existing frontend\dist build."
    } else {
        throw "Node.js 18 or newer is required to build the web UI (frontend\dist is missing). Install it from https://nodejs.org/ (LTS), answer Y to the winget prompt when re-running this installer, or run: winget install -e --id OpenJS.NodeJS.LTS --source winget --accept-package-agreements --accept-source-agreements"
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
