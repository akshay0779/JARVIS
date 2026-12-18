$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$LogsDir = Join-Path $Root "logs"
New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null
Set-Content -Path (Join-Path $LogsDir "stop.signal") -Value "stop"

foreach ($pidFile in @("watchdog.pid", "backend.pid", "frontend.pid")) {
    $full = Join-Path $LogsDir $pidFile
    if (Test-Path $full) {
        $procId = [int](Get-Content $full -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($procId) {
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        }
        Remove-Item $full -Force -ErrorAction SilentlyContinue
    }
}
Write-Host "JARVIS background servers stopped." -ForegroundColor Yellow
