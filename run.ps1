$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
    Write-Host "[VoxPilot] Created .env from .env.example"
}

$VenvPy = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Write-Host "[VoxPilot] Creating Python virtual environment..."
    python -m venv (Join-Path $Root "backend\.venv")
    & $VenvPy -m pip install --upgrade pip
    & $VenvPy -m pip install -e (Join-Path $Root "backend[dev]")
}

if (-not (Test-Path (Join-Path $Root "frontend\node_modules"))) {
    Write-Host "[VoxPilot] Installing frontend dependencies..."
    Push-Location (Join-Path $Root "frontend")
    npm install
    Pop-Location
}

$BackendEnv = Join-Path $Root "backend\.env"
$RootEnv = Join-Path $Root ".env"
if ((Test-Path $RootEnv) -and -not (Test-Path $BackendEnv)) {
    foreach ($line in Get-Content $RootEnv) {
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
    Write-Host "[VoxPilot] Loaded root .env into backend process environment"
}

Write-Host "[VoxPilot] Starting backend on http://127.0.0.1:8000 ..."
$BackendProc = Start-Process -FilePath $VenvPy -ArgumentList "-m uvicorn app.main:app --host 0.0.0.0 --port 8000" -WorkingDirectory (Join-Path $Root "backend") -PassThru

Write-Host "[VoxPilot] Starting frontend PWA on http://localhost:5173 ..."
try {
    Push-Location (Join-Path $Root "frontend")
    npm run dev
} finally {
    Pop-Location
    if ($BackendProc -and -not $BackendProc.HasExited) {
        Stop-Process -Id $BackendProc.Id -Force
    }
}
