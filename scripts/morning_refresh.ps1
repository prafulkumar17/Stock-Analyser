# Morning routine — refresh the daily-expiring Upstox token, then (re)start the
# paper-trading server so it picks up the new token.
#
# Upstox access tokens expire every day (~3:30 AM IST). This opens the Upstox
# login in your browser; you complete the mobile OTP + PIN (the only manual
# step — SMS OTP can't be automated), and the login script writes the fresh
# token into .env. Then this restarts the server with the new token.
#
# Registered as a Windows Scheduled Task ("UpstoxDailyRefresh") to run each
# weekday morning. To run it by hand any time:
#     powershell -ExecutionPolicy Bypass -File scripts\morning_refresh.ps1
$ErrorActionPreference = 'Stop'

$Repo   = 'C:\Personal_1\Praful\stock_codd'
$Py     = Join-Path $Repo 'stockEnv\Scripts\python.exe'
$LogDir = Join-Path $Repo 'logs'
$OutLog = Join-Path $LogDir 'server.out.log'
$ErrLog = Join-Path $LogDir 'server.err.log'

Set-Location $Repo
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }

# --- 1. Refresh the Upstox token (interactive: browser OTP + PIN) -------------
Write-Host "[morning_refresh] Opening Upstox login. Complete the mobile OTP + PIN in the browser..."
& $Py -m src.broker.upstox_login
if ($LASTEXITCODE -ne 0) {
    Write-Warning "[morning_refresh] Upstox login failed (exit $LASTEXITCODE). Server NOT restarted; old token unchanged."
    exit 1
}
Write-Host "[morning_refresh] Token refreshed in .env."

# --- 2. Stop any running server for this project -----------------------------
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -like '*uvicorn*src.main:app*' } |
    ForEach-Object {
        Write-Host "[morning_refresh] Stopping old server PID $($_.ProcessId)"
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
Start-Sleep -Seconds 2

# --- 3. Start a fresh server (detached, logs to file) ------------------------
Start-Process -FilePath $Py -ArgumentList '-m','uvicorn','src.main:app' `
    -WorkingDirectory $Repo -WindowStyle Hidden `
    -RedirectStandardOutput $OutLog -RedirectStandardError $ErrLog
Write-Host "[morning_refresh] Server restarted with fresh token."
Write-Host "[morning_refresh] Logs: $ErrLog"
