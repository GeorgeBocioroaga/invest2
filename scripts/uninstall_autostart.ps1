# Oprește pornirea automată a Invest2 la logare (șterge sarcina din Task Scheduler creată de install_autostart.ps1).
#   powershell -ExecutionPolicy Bypass -File scripts\uninstall_autostart.ps1

param([string]$TaskName = "Invest2")

$ErrorActionPreference = "Stop"
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Sarcina '$TaskName' a fost ștearsă. Serverul pornit de ea (dacă rulează) se oprește la închiderea sesiunii."
} else {
    Write-Host "Nu există o sarcină '$TaskName'."
}
