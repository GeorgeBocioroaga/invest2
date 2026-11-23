# Pornește invest2 (dacă nu rulează deja) și îl deschide în browser. Îl folosește iconița de pe desktop
# (scripts\create_desktop_shortcut.ps1). Serverul rulează ascuns, cu jurnalul în data\server.log, până îl oprești
# cu scripts\stop_invest2.ps1 sau până închizi calculatorul.
#
#   powershell -ExecutionPolicy Bypass -File scripts\start_invest2.ps1 [-Port 8000] [-NoBrowser]

param(
    [int]$Port = 8000,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$url = "http://127.0.0.1:$Port"

function Test-Invest2 {
    try { return (Invoke-WebRequest "$url/health" -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 }
    catch { return $false }
}

if (-not (Test-Invest2)) {
    $python = (Get-Command python -ErrorAction Stop).Source
    $log = Join-Path $project "data\server.log"
    $command = "Set-Location -LiteralPath '$project'; & '$python' -m uvicorn app.main:app --host 127.0.0.1 --port $Port *>> '$log'"
    Start-Process powershell.exe -WindowStyle Hidden `
        -ArgumentList "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-Command", $command
    $deadline = (Get-Date).AddSeconds(90)
    while (-not (Test-Invest2) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 700 }
}

if (-not $NoBrowser) { Start-Process $url }
