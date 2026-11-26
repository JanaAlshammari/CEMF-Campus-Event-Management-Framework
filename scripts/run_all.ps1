# Starts every implemented CEMF service (and the frontend) in its own PowerShell window.
# Usage, from the project root:   .\scripts\run_all.ps1
# Close a window (or press Ctrl+C in it) to stop that service.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$activate = Join-Path $root "venv\Scripts\Activate.ps1"

if (-not (Test-Path $activate)) {
    Write-Host "Virtual environment not found. Run: python -m venv venv; pip install -r requirements.txt"
    exit 1
}

$services = [ordered]@{
    "club_service"         = 8001
    "event_service"        = 8002
    "registration_service" = 8003
    "attendance_service"   = 8004
    "feedback_service"     = 8005
    "resource_service"     = 8006
}

foreach ($name in $services.Keys) {
    $port = $services[$name]
    if (-not (Test-Path (Join-Path $root "services\$name\main.py"))) {
        Write-Host "[skip] $name (not implemented yet)"
        continue
    }
    $command = "Set-Location '$root'; & '$activate'; `$Host.UI.RawUI.WindowTitle = 'CEMF $name :$port'; uvicorn services.$name.main:app --reload --port $port"
    Start-Process powershell -ArgumentList "-NoExit", "-Command", $command
    Write-Host "[start] $name -> http://localhost:$port/docs"
}

$frontend = "Set-Location '$root'; & '$activate'; `$Host.UI.RawUI.WindowTitle = 'CEMF frontend :5500'; python -m http.server 5500 --directory frontend"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $frontend
Write-Host "[start] frontend -> http://localhost:5500"
