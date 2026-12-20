$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $python) { $python = Get-Command py -ErrorAction SilentlyContinue }
if (-not $python) {
    Write-Error 'Python 3 is required to run the local compatibility probe.'
}
# The local service prefers 9480 and moves to the next free loopback port when
# that one is already occupied.  The port is shared with patch_client.py and
# local_server.py through OFFLINE_PORT.
$basePort = 9480
$portLimit = 9999
# Remove only stale copies of this local server inside the offline port range.
$listeners = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -ge $basePort -and $_.LocalPort -le $portLimit })
foreach ($c in $listeners) {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($c.OwningProcess)" -ErrorAction SilentlyContinue
    if ($proc.CommandLine -match 'local_server\.py') { Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue }
}
Start-Sleep -Milliseconds 200
$offlinePort = $basePort
while ($offlinePort -le $portLimit) {
    $occupied = Get-NetTCPConnection -LocalPort $offlinePort -State Listen -ErrorAction SilentlyContinue
    if (-not $occupied) { break }
    $offlinePort++
}
if ($offlinePort -gt $portLimit) {
    Write-Error "No free loopback port in the range $basePort-$portLimit."
}
$env:OFFLINE_PORT = "$offlinePort"
Write-Host "Offline service port: $offlinePort"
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
$server = Start-Process -FilePath $python.Source -ArgumentList @('-u', (Join-Path $root 'local_server.py')) -WorkingDirectory $root -PassThru -WindowStyle Hidden
$game = $null
try {
    Start-Sleep -Milliseconds 400
    $game = Start-Process -FilePath (Join-Path $root 'game_offline.exe') -ArgumentList "http://127.0.0.1:$offlinePort/" -WorkingDirectory $root -PassThru -Wait
} finally {
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
    if ($game -and -not $game.HasExited) { Stop-Process -Id $game.Id -Force -ErrorAction SilentlyContinue }
}
