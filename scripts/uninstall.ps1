# VoxPilot uninstaller for Windows PowerShell.
#
# From a checkout (or double-click "Uninstall VoxPilot.bat"):
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\uninstall.ps1
#
# From the internet (remote install at %LOCALAPPDATA%\Programs\VoxPilot):
#   irm https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/uninstall.ps1 | iex
#
# Options:
#   -PurgeData        Also delete local data (SQLite DB, encrypted keys, voices, weights) and .env
#   -InstallDir DIR   Target folder for remote installs (default: %LOCALAPPDATA%\Programs\VoxPilot)
#
# By default VoxPilot is stopped, shortcuts are removed, and generated runtime files
# (venv, node_modules, built UI) are deleted. In a source checkout the source tree
# and .env / backend\data are kept; in a remote install only .env, backend\data,
# and the .voxpilot-remote-install marker are kept so a second run with -PurgeData
# can finish the job. A custom VOXPILOT_DATA_DIR outside the install folder is never deleted.

[CmdletBinding()]
param(
    [switch]$PurgeData,
    [string]$InstallDir = "",
    [string]$SourceRoot = ""
)

$ErrorActionPreference = "Stop"

function Write-Step([string]$Message) {
    Write-Host "[VoxPilot] $Message" -ForegroundColor Cyan
}

function Write-Ok([string]$Message) {
    Write-Host "[VoxPilot] $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "[VoxPilot] $Message" -ForegroundColor Yellow
}

function Get-NormalizedPath([string]$PathValue) {
    $full = [System.IO.Path]::GetFullPath($PathValue)
    if ($full.Length -gt 3) {
        $full = $full.TrimEnd('\', '/')
    }
    return $full
}

function Test-PathInside([string]$Child, [string]$Parent) {
    $childPath = Get-NormalizedPath $Child
    $parentPath = Get-NormalizedPath $Parent
    if ($childPath.Equals($parentPath, [System.StringComparison]::OrdinalIgnoreCase)) {
        return $true
    }
    $prefix = $parentPath.TrimEnd('\') + '\'
    return $childPath.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)
}

function Remove-TreeExcept {
    param(
        [Parameter(Mandatory = $true)][string]$RootPath,
        [string[]]$KeepPaths = @()
    )
    $rootFull = Get-NormalizedPath $RootPath
    $keep = New-Object System.Collections.Generic.List[string]
    foreach ($pathValue in $KeepPaths) {
        if (-not $pathValue) { continue }
        $full = Get-NormalizedPath $pathValue
        if (-not (Test-PathInside $full $rootFull)) { continue }
        if ($full.Equals($rootFull, [System.StringComparison]::OrdinalIgnoreCase)) { continue }
        $lower = $full.ToLowerInvariant()
        if (-not $keep.Contains($lower)) { $keep.Add($lower) }
    }

    function Remove-Children([string]$DirPath) {
        foreach ($item in Get-ChildItem -LiteralPath $DirPath -Force) {
            $full = Get-NormalizedPath $item.FullName
            $lower = $full.ToLowerInvariant()
            if ($keep.Contains($lower)) { continue }
            $isAncestor = $false
            foreach ($kept in $keep) {
                if ($kept.StartsWith($lower + '\', [System.StringComparison]::Ordinal)) {
                    $isAncestor = $true
                    break
                }
            }
            $isDir = $item -is [System.IO.DirectoryInfo]
            if ($isAncestor -and $isDir) {
                Remove-Children $full
            } else {
                Remove-Item -LiteralPath $full -Recurse -Force -ErrorAction Stop
            }
        }
    }

    if (Test-Path -LiteralPath $rootFull) {
        Remove-Children $rootFull
    }
}

function Get-ConfiguredDataDir([string]$RootPath) {
    $value = $env:VOXPILOT_DATA_DIR
    $envFile = Join-Path $RootPath ".env"
    if ((-not $value) -and (Test-Path -LiteralPath $envFile)) {
        foreach ($line in Get-Content -LiteralPath $envFile -ErrorAction Stop) {
            $trimmed = ([string]$line).Trim()
            if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
            $idx = $trimmed.IndexOf("=")
            if ($idx -lt 1) { continue }
            $key = $trimmed.Substring(0, $idx).Trim()
            if ($key -eq "VOXPILOT_DATA_DIR") {
                $parsed = $trimmed.Substring($idx + 1).Trim().Trim('"').Trim("'")
                if ($parsed) { $value = $parsed }
                break
            }
        }
    }
    if (-not $value) { $value = "./data" }
    if ([System.IO.Path]::IsPathRooted($value)) {
        return Get-NormalizedPath $value
    }
    $backendDir = Join-Path $RootPath "backend"
    return Get-NormalizedPath (Join-Path $backendDir $value)
}

function Stop-VoxPilotProcesses([string]$RootPath) {
    $venvPrefix = Get-NormalizedPath (Join-Path $RootPath "backend\.venv")
    $startScript = Get-NormalizedPath (Join-Path $RootPath "scripts\start.ps1")
    $backendIds = @()
    $launcherIds = @()
    try {
        $all = Get-CimInstance Win32_Process -ErrorAction Stop
    } catch {
        Write-Warn "Could not inspect running processes: $($_.Exception.Message)"
        return
    }
    foreach ($proc in $all) {
        $cmd = [string]$proc.CommandLine
        if (-not $cmd) { continue }
        $isBackend = ([string]$proc.Name -match '^(python|pythonw)(\.exe)?$') -and
            ($cmd.IndexOf($venvPrefix, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) -and
            ($cmd -match 'uvicorn')
        if ($isBackend) {
            $backendIds += [int]$proc.ProcessId
            continue
        }
        $isLauncher = ([string]$proc.Name -match '^powershell(\.exe)?$') -and
            ($cmd.IndexOf($startScript, [System.StringComparison]::OrdinalIgnoreCase) -ge 0)
        if ($isLauncher) {
            $launcherIds += [int]$proc.ProcessId
        }
    }
    if ($backendIds.Count -eq 0 -and $launcherIds.Count -eq 0) {
        Write-Step "No running VoxPilot process found for $RootPath."
        return
    }
    Write-Step "Stopping running VoxPilot processes ..."
    foreach ($procId in ($backendIds + $launcherIds)) {
        try {
            Stop-Process -Id $procId -Force -ErrorAction Stop
        } catch {
            if (Get-Process -Id $procId -ErrorAction SilentlyContinue) {
                Write-Warn "Could not stop process ${procId}: $($_.Exception.Message)"
            }
        }
    }
    Start-Sleep -Milliseconds 500
}

function Remove-Shortcuts([string]$RootPath) {
    $startBat = Get-NormalizedPath (Join-Path $RootPath "Start VoxPilot.bat")
    $desktop = [Environment]::GetFolderPath("Desktop")
    $programs = [Environment]::GetFolderPath("Programs")
    $links = @(
        (Join-Path $desktop "VoxPilot.lnk"),
        (Join-Path $programs "VoxPilot.lnk")
    )
    foreach ($lnkPath in $links) {
        if (-not (Test-Path -LiteralPath $lnkPath)) { continue }
        $owned = $false
        try {
            $ws = New-Object -ComObject WScript.Shell
            $shortcut = $ws.CreateShortcut($lnkPath)
            if ($shortcut.TargetPath) {
                $target = Get-NormalizedPath ([string]$shortcut.TargetPath)
                if ($target.Equals($startBat, [System.StringComparison]::OrdinalIgnoreCase)) {
                    $owned = $true
                }
            }
        } catch {
            Write-Warn "Could not inspect shortcut ${lnkPath}: $($_.Exception.Message)"
        }
        if ($owned) {
            Remove-Item -LiteralPath $lnkPath -Force -ErrorAction Stop
            Write-Ok "Removed shortcut: $lnkPath"
        } else {
            Write-Warn "Keeping shortcut not linked to this install: $lnkPath"
        }
    }
}

# Locate the installation: explicit remote target, local checkout, or piped remote default.
$scriptDir = $null
if ($PSScriptRoot) {
    $scriptDir = $PSScriptRoot
} elseif ($MyInvocation.MyCommand.Path) {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
}

$defaultRemote = Get-NormalizedPath (Join-Path $env:LOCALAPPDATA "Programs\VoxPilot")
$root = $null
$isRemote = $false
if ($InstallDir) {
    $root = Get-NormalizedPath $InstallDir
    $isRemote = $true
} elseif ($SourceRoot) {
    $root = Get-NormalizedPath $SourceRoot
    $marker = Join-Path $root ".voxpilot-remote-install"
    if ((Test-Path -LiteralPath $marker) -or $root.Equals($defaultRemote, [System.StringComparison]::OrdinalIgnoreCase)) {
        $isRemote = $true
    }
} elseif ($scriptDir) {
    $candidate = Get-NormalizedPath (Split-Path -Parent $scriptDir)
    if (Test-Path -LiteralPath (Join-Path $candidate "backend\pyproject.toml")) {
        $root = $candidate
        $marker = Join-Path $candidate ".voxpilot-remote-install"
        if ((Test-Path -LiteralPath $marker) -or $candidate.Equals($defaultRemote, [System.StringComparison]::OrdinalIgnoreCase)) {
            $isRemote = $true
        }
    }
}
if (-not $root) {
    $target = $env:VOXPILOT_INSTALL_DIR
    if (-not $target) { $target = $defaultRemote }
    $root = Get-NormalizedPath $target
    $isRemote = $true
}

$isCheckout = Test-Path -LiteralPath (Join-Path $root "backend\pyproject.toml")
$hasMarker = Test-Path -LiteralPath (Join-Path $root ".voxpilot-remote-install")
$rootExists = Test-Path -LiteralPath $root

if ($isRemote) {
    if ($rootExists -and -not ($isCheckout -or $hasMarker)) {
        throw "Refusing to remove '$root': it does not look like a VoxPilot install (missing backend\pyproject.toml and .voxpilot-remote-install)."
    }
    Write-Step "Uninstalling VoxPilot from $root ..."
} else {
    Write-Step "Uninstalling VoxPilot runtime files from source checkout $root ..."
}
if (-not $rootExists) {
    Write-Warn "VoxPilot folder not found at $root; cleaning shortcuts and stopping any matching process anyway."
}

# Do not hold the install folder as the current directory while deleting it.
try {
    $currentDir = Get-NormalizedPath (Get-Location).Path
    if (Test-PathInside $currentDir $root) {
        Set-Location -LiteralPath $env:TEMP
    }
} catch {
    Write-Warn "Could not leave install directory before cleanup: $($_.Exception.Message)"
}

Stop-VoxPilotProcesses $root
Remove-Shortcuts $root

$envFile = Join-Path $root ".env"
$backendEnvFile = Join-Path $root "backend\.env"
$dataDir = Get-ConfiguredDataDir $root
$defaultDataDir = Get-NormalizedPath (Join-Path $root "backend\data")
$dataInsideRoot = Test-PathInside $dataDir $root
$dataIsDefault = $dataDir.Equals($defaultDataDir, [System.StringComparison]::OrdinalIgnoreCase)

if (-not $isRemote) {
    # Source checkout: remove generated runtime/build files, keep the git tree.
    $generated = @(
        (Join-Path $root "backend\.venv"),
        (Join-Path $root "backend\voxpilot_backend.egg-info"),
        (Join-Path $root "frontend\node_modules"),
        (Join-Path $root "frontend\dist"),
        (Join-Path $root "frontend\.vite"),
        (Join-Path $root "frontend\tsconfig.tsbuildinfo")
    )
    foreach ($pathValue in $generated) {
        if (Test-Path -LiteralPath $pathValue) {
            Remove-Item -LiteralPath $pathValue -Recurse -Force -ErrorAction Stop
            Write-Ok "Removed generated file: $pathValue"
        }
    }
    if ($PurgeData) {
        if (Test-Path -LiteralPath $envFile) {
            Remove-Item -LiteralPath $envFile -Force -ErrorAction Stop
            Write-Ok "Removed config file: $envFile"
        }
        if (Test-Path -LiteralPath $backendEnvFile) {
            Remove-Item -LiteralPath $backendEnvFile -Force -ErrorAction Stop
            Write-Ok "Removed config file: $backendEnvFile"
        }
        if ($dataInsideRoot -and (Test-Path -LiteralPath $dataDir)) {
            Remove-Item -LiteralPath $dataDir -Recurse -Force -ErrorAction Stop
            Write-Ok "Purged data directory: $dataDir"
        } elseif (-not $dataInsideRoot) {
            Write-Warn "Custom VOXPILOT_DATA_DIR is outside the checkout and was left untouched: $dataDir"
        }
    } else {
        if ($dataInsideRoot -and (Test-Path -LiteralPath $dataDir)) {
            Write-Warn "Kept your data at: $dataDir"
        } elseif (-not $dataInsideRoot) {
            Write-Warn "Custom VOXPILOT_DATA_DIR was left untouched: $dataDir"
        }
        if (Test-Path -LiteralPath $envFile) {
            Write-Warn "Kept your config at: $envFile"
        }
        Write-Warn "To delete data and .env as well, run again with -PurgeData."
    }
    Write-Ok "Source checkout kept at $root; runtime environment and build files were removed."
} else {
    if (-not $rootExists) {
        Write-Warn "Nothing to remove at $root."
    } elseif ($PurgeData) {
        if (-not $dataInsideRoot -and (Test-Path -LiteralPath $dataDir)) {
            Write-Warn "Custom VOXPILOT_DATA_DIR is outside the install folder and was left untouched: $dataDir"
        }
        Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction Stop
        Write-Ok "Removed install directory: $root"
    } else {
        $markerFile = Join-Path $root ".voxpilot-remote-install"
        $keepPaths = @($envFile, $backendEnvFile, $dataDir, $markerFile)
        Remove-TreeExcept -RootPath $root -KeepPaths $keepPaths
        Write-Ok "Removed VoxPilot program files from $root"
        if (Test-Path -LiteralPath $envFile) {
            Write-Warn "Kept your config at: $envFile"
        }
        if (Test-Path -LiteralPath $dataDir) {
            Write-Warn "Kept your data at: $dataDir"
        } elseif (-not $dataInsideRoot) {
            Write-Warn "Custom VOXPILOT_DATA_DIR was left untouched: $dataDir"
        }
        Write-Warn "To delete the kept data and .env, run the uninstaller again with -PurgeData, or delete the remaining folder."
    }
}

if (-not $dataIsDefault) {
    Write-Warn "Configured data directory: $dataDir"
}
Write-Ok "VoxPilot uninstall finished."
