# Pune pe desktop iconița „invest2”: pornește aplicația (dacă nu rulează) și o deschide în browser.
# Se poate rula din nou oricând (suprascrie scurtătura).
#
#   powershell -ExecutionPolicy Bypass -File scripts\create_desktop_shortcut.ps1

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")
$path = Join-Path $desktop "invest2.lnk"

$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($path)
$link.TargetPath = Join-Path $env:WINDIR "System32\WindowsPowerShell\v1.0\powershell.exe"
$link.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$project\scripts\start_invest2.ps1`""
$link.WorkingDirectory = $project
$link.IconLocation = "$project\app\web\static\img\invest2.ico,0"
$link.Description = "Pornește invest2 și îl deschide în browser (http://127.0.0.1:8000)"
$link.WindowStyle = 7  # minimized: the console window does not flash in front
$link.Save()
Write-Host "Iconița e pe desktop: $path"
