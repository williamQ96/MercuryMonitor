param([Parameter(Mandatory=$true)][ipaddress]$ServerIP)
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    $address = $ServerIP.IPAddressToString
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    & $python -B -c 'import sys; from network import endpoint; endpoint(sys.argv[1])' $address
    if ($LASTEXITCODE -ne 0) { throw "Use a private IPv4 address." }
    New-Item -ItemType Directory -Force -Path build | Out-Null
    [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'build\relay.txt'),$address,[Text.Encoding]::ASCII)
    & $python -m PyInstaller --noconfirm --onefile --windowed --log-level WARN --name MercuryMonitor --icon Mercury.ico --add-data "build/relay.txt:." --exclude-module collector --exclude-module snapshot --exclude-module ssh_config --exclude-module ssh_dialog --exclude-module paramiko monitor.py
    if ($LASTEXITCODE -ne 0) { throw "Viewer build failed." }
    Get-FileHash "dist\MercuryMonitor.exe"
} finally { Pop-Location }
