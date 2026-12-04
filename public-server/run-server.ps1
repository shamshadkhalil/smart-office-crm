# Demo runner for Windows. Starts the portal on http://127.0.0.1:8800 and restarts it if it exits.
$ErrorActionPreference = 'Continue'
$dir = $PSScriptRoot
$python = 'python'
while ($true) {
    & $python (Join-Path $dir 'server.py')
    Start-Sleep -Seconds 10
}
