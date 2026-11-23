# Pornește Invest2 automat la logare (Task Scheduler), ca joburile Reddit și backtestul să nu aibă goluri
# (cerința OPS-05, decizia D4). Sarcina rulează doar cât ești logat, cu contul tău, fără parolă salvată.
#
# Instalare (o singură dată, din folderul proiectului):
#   powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
# Dezinstalare:
#   powershell -ExecutionPolicy Bypass -File scripts\uninstall_autostart.ps1
#
# Ieșirea serverului (loguri JSON) se adaugă în data\server.log. Aplicația ascultă doar pe 127.0.0.1.

param(
    [int]$Port = 8000,
    [string]$TaskName = "Invest2",
    [int]$DelayMinutes = 1
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$python = (Get-Command python -ErrorAction Stop).Source
$log = Join-Path $project "data\server.log"

if (-not (Test-Path (Join-Path $project "app\main.py"))) {
    throw "Nu găsesc app\main.py în $project; rulează scriptul din folderul scripts al proiectului."
}

$command = "Set-Location -LiteralPath '$project'; & '$python' -m uvicorn app.main:app --host 127.0.0.1 --port $Port *>> '$log'"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -Command `"$command`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$trigger.Delay = "PT$($DelayMinutes)M"  # după logare, ca rețeaua să fie pornită
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "Invest2 - http://127.0.0.1:$Port (pornit la logare)" -Force | Out-Null

Write-Host "Sarcina '$TaskName' e instalată: Invest2 pornește la logare, după $DelayMinutes min, pe http://127.0.0.1:$Port"
Write-Host "Pornire acum, fără logare nouă:  Start-ScheduledTask -TaskName $TaskName"
Write-Host "Loguri: $log"
