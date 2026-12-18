$ErrorActionPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$LogsDir = Join-Path $Root "logs"
New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null

$WatchdogPidFile = Join-Path $LogsDir "watchdog.pid"
$BackendPidFile = Join-Path $LogsDir "backend.pid"
$FrontendPidFile = Join-Path $LogsDir "frontend.pid"
$StopSignalFile = Join-Path $LogsDir "stop.signal"

# Exit if another watchdog instance is already alive
if (Test-Path $WatchdogPidFile) {
    $oldPid = [int](Get-Content $WatchdogPidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($oldPid -and $oldPid -ne $PID -and (Get-Process -Id $oldPid -ErrorAction SilentlyContinue)) {
        exit 0
    }
}

Remove-Item $StopSignalFile -Force -ErrorAction SilentlyContinue
Set-Content -Path $WatchdogPidFile -Value $PID

function Test-PortOpen($port) {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $async = $client.BeginConnect('127.0.0.1', $port, $null, $null)
        $ok = $async.AsyncWaitHandle.WaitOne(400, $false)
        if ($ok -and $client.Connected) {
            $client.EndConnect($async)
            $client.Close()
            return $true
        }
        $client.Close()
        return $false
    } catch {
        return $false
    }
}

function Ensure-Backend {
    if (Test-PortOpen 8000) { return }
    $py = Join-Path $BackendDir "venv\Scripts\python.exe"
    $outLog = Join-Path $LogsDir "backend.log"
    $errLog = Join-Path $LogsDir "backend.err.log"
    $proc = Start-Process -FilePath $py `
        -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000") `
        -WorkingDirectory $BackendDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $outLog `
        -RedirectStandardError $errLog `
        -PassThru
    if ($proc) {
        Set-Content -Path $BackendPidFile -Value $proc.Id
    }
}

function Ensure-Frontend {
    if (Test-PortOpen 5173) { return }
    $nodeExe = (Get-Command node.exe -ErrorAction SilentlyContinue).Source
    if (-not $nodeExe) { $nodeExe = "C:\Program Files\nodejs\node.exe" }
    $viteCli = Join-Path $FrontendDir "node_modules\vite\bin\vite.js"
    $outLog = Join-Path $LogsDir "frontend.log"
    $errLog = Join-Path $LogsDir "frontend.err.log"
    $proc = Start-Process -FilePath $nodeExe `
        -ArgumentList @($viteCli, "preview", "--host", "127.0.0.1", "--port", "5173") `
        -WorkingDirectory $FrontendDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $outLog `
        -RedirectStandardError $errLog `
        -PassThru
    if ($proc) {
        Set-Content -Path $FrontendPidFile -Value $proc.Id
    }
}

while (-not (Test-Path $StopSignalFile)) {
    Ensure-Backend
    Ensure-Frontend
    Start-Sleep -Seconds 3
}

Remove-Item $StopSignalFile -Force -ErrorAction SilentlyContinue
Remove-Item $WatchdogPidFile -Force -ErrorAction SilentlyContinue
