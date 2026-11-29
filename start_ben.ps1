<#
.SYNOPSIS
    Launch BEN Personal AI Backend and Desktop Companion cleanly in one command.
.EXAMPLE
    .\start_ben.ps1
    .\start_ben.ps1 -BackendOnly
    .\start_ben.ps1 -DesktopOnly
#>

param(
    [switch]$BackendOnly,
    [switch]$DesktopOnly
)

$ErrorActionPreference = "Stop"
$ProjectRoot = $PSScriptRoot
Set-Location $ProjectRoot

$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$PythonExe = if (Test-Path $VenvPython) { $VenvPython } else { "python" }

$BackendUrl = "http://127.0.0.1:8000/api/chat/status"
$BackendProc = $null

function Test-BackendOnline {
    try {
        $resp = Invoke-WebRequest -Uri $BackendUrl -UseBasicParsing -TimeoutSec 2
        return ($resp.StatusCode -eq 200)
    } catch {
        return $false
    }
}

Write-Host "=== Starting BEN Personal AI Agent ===" -ForegroundColor Cyan

if (-not $DesktopOnly) {
    if (Test-BackendOnline) {
        Write-Host "[OK] BEN FastAPI backend already running on http://127.0.0.1:8000" -ForegroundColor Green
    } else {
        Write-Host "[..] Launching FastAPI backend (run.py)..." -ForegroundColor Yellow
        $RunScript = Join-Path $ProjectRoot "run.py"
        if ($BackendOnly) {
            & $PythonExe $RunScript
            exit $LASTEXITCODE
        }

        $BackendProc = Start-Process -FilePath $PythonExe `
            -ArgumentList "`"$RunScript`"" `
            -WorkingDirectory $ProjectRoot `
            -WindowStyle Hidden `
            -PassThru

        $ready = $false
        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Milliseconds 500
            if (Test-BackendOnline) {
                $ready = $true
                break
            }
        }

        if ($ready) {
            Write-Host "[OK] BEN backend online on http://127.0.0.1:8000" -ForegroundColor Green
        } else {
            Write-Warning "Backend did not respond within 15 seconds; desktop companion will keep polling."
        }
    }
}

if (-not $BackendOnly) {
    $DesktopScript = Join-Path $ProjectRoot "desktop\app.py"
    Write-Host "[..] Launching BEN Desktop Companion (desktop/app.py)..." -ForegroundColor Cyan
    Write-Host "    Hotkeys: Ctrl+Shift+Space (Summon) | Ctrl+Shift+V (Voice) | Ctrl+Shift+Esc (Stop)" -ForegroundColor DarkGray
    try {
        & $PythonExe $DesktopScript
    } finally {
        if ($BackendProc -and -not $BackendProc.HasExited) {
            Write-Host "[..] Stopping backend process (PID $($BackendProc.Id))..." -ForegroundColor Yellow
            Stop-Process -Id $BackendProc.Id -Force -ErrorAction SilentlyContinue
        }
    }
}
