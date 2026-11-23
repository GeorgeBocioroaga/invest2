# Waits for the Arctic Shift import (scripts\arctic_import.py) to finish, then downloads the daily prices and
# computes the historical backtest (python -m app.cli reddit-history --skip-import). Output in data\arctic_import.log.
#
#   powershell -ExecutionPolicy Bypass -File scripts\after_arctic_import.ps1 -ImportPid <pid>

param([int]$ImportPid)

$project = Split-Path -Parent $PSScriptRoot
if ($ImportPid) { Wait-Process -Id $ImportPid -ErrorAction SilentlyContinue }
Set-Location -LiteralPath $project
$env:PYTHONIOENCODING = "utf-8"
$python = (Get-Command python).Source
$log = Join-Path $project "data\arctic_import.log"
Add-Content -Path $log -Value "--- prices and historical backtest, $(Get-Date -Format s) ---" -Encoding utf8
& cmd.exe /c "`"$python`" -m app.cli reddit-history --skip-import >> `"$log`" 2>&1"
Add-Content -Path $log -Value "--- done, $(Get-Date -Format s) ---" -Encoding utf8
