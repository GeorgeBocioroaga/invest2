# Oprește serverul invest2 pornit de iconița de pe desktop (procesul care ascultă pe port).
#
#   powershell -ExecutionPolicy Bypass -File scripts\stop_invest2.ps1 [-Port 8000]

param([int]$Port = 8000)

$listeners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if (-not $listeners) { Write-Host "invest2 nu rulează pe portul $Port."; return }
foreach ($pid_ in ($listeners.OwningProcess | Sort-Object -Unique)) {
    $proc = Get-Process -Id $pid_ -ErrorAction SilentlyContinue
    if ($proc -and $proc.ProcessName -like "python*") {
        Stop-Process -Id $pid_ -Confirm:$false
        Write-Host "invest2 oprit (proces $pid_)."
    } else {
        Write-Host "Pe portul $Port ascultă alt program ($($proc.ProcessName)); nu l-am oprit."
    }
}
