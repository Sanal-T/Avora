# Run on each staff PC. Send only the .pub file to the administrator.
param([string]$Server)
$ErrorActionPreference = "Stop"
$sshFolder = Join-Path $HOME ".ssh"
$key = Join-Path $sshFolder "interext_staff"
if (!(Test-Path -LiteralPath $key)) {
    New-Item -ItemType Directory -Path $sshFolder -Force | Out-Null
    ssh-keygen.exe -t ed25519 -f $key -C "interext-staff"
    if ($LASTEXITCODE) { throw "Could not create staff key" }
    Write-Host "Give the administrator only the public file at $key.pub"
    exit 0
}
if (!$Server) { Write-Host "Public key at $key.pub. Once approved run this script with -Server and the server IPv4 address."; exit 0 }
if ([System.Net.IPAddress]::Parse($Server).AddressFamily -ne 'InterNetwork') { throw "IPv4 address required" }
Write-Host "Compare the SSH fingerprint with the administrator's verified fingerprint on first connection."
Write-Host "After connecting, leave this window open and use the following local addresses."
Write-Host "AVORA      http://127.0.0.1:15173"
Write-Host "Scheduler  http://127.0.0.1:15050"
Write-Host "Quotation  http://127.0.0.1:17000"
ssh.exe -NT -o IdentitiesOnly=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=20 -o StrictHostKeyChecking=ask -i $key -L 127.0.0.1:15173:127.0.0.1:5173 -L 127.0.0.1:15050:127.0.0.1:5050 -L 127.0.0.1:17000:127.0.0.1:7000 "interext-staff@$Server"
if ($LASTEXITCODE) { throw "Staff tunnel could not connect or has closed" }
