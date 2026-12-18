$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Vbs = Join-Path $Root "start_jarvis_background.vbs"
Write-Host "Starting JARVIS continuous background service..." -ForegroundColor Cyan
Start-Process -FilePath "wscript.exe" -ArgumentList "`"$Vbs`""
Start-Sleep -Seconds 3
Start-Process "http://127.0.0.1:5173/"
