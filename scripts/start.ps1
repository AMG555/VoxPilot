# VoxPilot launcher for Windows PowerShell.
# Starts the local backend (which also serves the built web UI) and opens it in your browser.
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start.ps1 [-NoBrowser]

param(
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"

function Write-Step([string]$Message) {
    Write-Host "[VoxPilot] $Message" -ForegroundColor Cyan
}

if ($PSScriptRoot) {
    $Root = Split-Path -Parent $PSScriptRoot
} else {
    $Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
}

# Load root .env into the process environment without overriding already-set variables.
$EnvFile = Join-Path $Root ".env"
if (Test-Path $EnvFile) {
    foreach ($line in Get-Content $EnvFile) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
        $idx = $trimmed.IndexOf("=")
        if ($idx -lt 1) { continue }
        $key = $trimmed.Substring(0, $idx).Trim()
        $val = $trimmed.Substring($idx + 1).Trim().Trim('"').Trim("'")
        if (-not [Environment]::GetEnvironmentVariable($key, "Process")) {
            [Environment]::SetEnvironmentVariable($key, $val, "Process")
        }
    }
}

$HostAddr = if ($env:VOXPILOT_HOST) { $env:VOXPILOT_HOST } else { "127.0.0.1" }
$Port = if ($env:VOXPILOT_PORT) { $env:VOXPILOT_PORT } else { "8000" }

$VenvPy = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    throw "Python environment not found at backend\.venv. Run Install VoxPilot.bat first."
}
$DistIndex = Join-Path $Root "frontend\dist\index.html"
if (-not (Test-Path $DistIndex)) {
    throw "Built web UI not found at frontend\dist. Run Install VoxPilot.bat first."
}

$ProbeHost = $HostAddr
if ($HostAddr -eq "0.0.0.0" -or $HostAddr -eq "::") { $ProbeHost = "127.0.0.1" }
$Url = "http://${ProbeHost}:${Port}"
$HealthUrl = "$Url/api/system/health"
$ShouldOpen = (-not $NoBrowser) -and (-not $env:VOXPILOT_NO_BROWSER)

function Test-Healthy {
    try {
        $resp = Invoke-WebRequest -UseBasicParsing -Uri $HealthUrl -TimeoutSec 2
        return ($resp.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Test-PortListening {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect($ProbeHost, [int]$Port, $null, $null)
        if ($async.AsyncWaitHandle.WaitOne(600)) {
            $client.EndConnect($async)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

if (Test-Healthy) {
    Write-Step "VoxPilot is already running at $Url"
    if ($ShouldOpen) { Start-Process $Url }
    exit 0
}
if (Test-PortListening) {
    throw "Port $Port is already in use by another program. Set VOXPILOT_PORT in .env to a free port and try again."
}

Write-Step "Starting VoxPilot at $Url (press Ctrl+C to stop) ..."
$BackendProc = Start-Process -FilePath $VenvPy -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", $HostAddr, "--port", $Port) -WorkingDirectory (Join-Path $Root "backend") -PassThru -NoNewWindow

try {
    $ready = $false
    for ($i = 0; $i -lt 120; $i++) {
        if ($BackendProc.HasExited) {
            throw "VoxPilot backend exited early with code $($BackendProc.ExitCode). See the log output above."
        }
        if (Test-Healthy) {
            $ready = $true
            break
        }
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) {
        throw "VoxPilot backend did not become ready at $HealthUrl within 60 seconds."
    }
    Write-Host "[VoxPilot] Ready: $Url" -ForegroundColor Green
    if ($ShouldOpen) {
        try {
            Start-Process $Url
        } catch {
            Write-Host "[VoxPilot] Open $Url in your browser." -ForegroundColor Yellow
        }
    }
    Wait-Process -Id $BackendProc.Id
} finally {
    if ($BackendProc -and -not $BackendProc.HasExited) {
        Stop-Process -Id $BackendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
