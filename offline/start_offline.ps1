$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $python) { $python = Get-Command py -ErrorAction SilentlyContinue }
if (-not $python) {
    Write-Error 'Python 3 is required to run the local compatibility probe.'
}
# Rebuild the routed copy on each launch so fixes to the patcher cannot leave
# a stale game_offline.exe in use. The original game.exe remains untouched.
& $python.Source (Join-Path $root 'patch_client.py')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
# The default response set completes login, role creation, and the native
# initialization sequence. Override these variables only when probing a
# different protocol response.
if (-not $env:OFFLINE_MODE) { $env:OFFLINE_MODE = 'md5tokens' }
if (-not $env:OFFLINE_ASCII) { $env:OFFLINE_ASCII = '1' }
if (-not $env:OFFLINE_USER_SHAPE) { $env:OFFLINE_USER_SHAPE = 'validlocal' }
# Remove only a stale copy of this local server if it owns the loopback port.
$stale = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue
foreach ($c in $stale) {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($c.OwningProcess)" -ErrorAction SilentlyContinue
    if ($proc.CommandLine -match 'local_server\.py') { Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue }
}
$server = Start-Process -FilePath $python.Source -ArgumentList @('-u', (Join-Path $root 'local_server.py')) -WorkingDirectory $root -PassThru -WindowStyle Hidden
$game = $null
try {
    Start-Sleep -Milliseconds 400
    $game = Start-Process -FilePath (Join-Path $root 'game_offline.exe') -ArgumentList 'http://127.0.0.1:8080/' -WorkingDirectory $root -PassThru -Wait
} finally {
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
    if ($game -and -not $game.HasExited) { Stop-Process -Id $game.Id -Force -ErrorAction SilentlyContinue }
}
