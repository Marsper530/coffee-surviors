$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (Get-Command py -ErrorAction SilentlyContinue) {
    py -3 -X utf8 scripts/prepare-client.py
    if ($LASTEXITCODE -ne 0) { throw 'Client preparation failed' }
} else {
    throw 'Python launcher (py -3) is required to prepare the preserved client'
}
if (-not (Test-Path -LiteralPath '.env')) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $secret = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    "COFFEE_DB_PASSWORD=$secret`nCOFFEE_PORT=8787" | Set-Content -LiteralPath '.env' -Encoding ASCII
}
py -3 -X utf8 scripts/repair-db.py --startup
if ($LASTEXITCODE -ne 0) { throw 'Startup checks or automatic database recovery failed; preserve .env and the database volume' }
$port = ((Get-Content -LiteralPath '.env' | Where-Object { $_ -match '^COFFEE_PORT=' }) -replace '^COFFEE_PORT=','')
if (-not $port) { $port = '8786' }
Write-Host "Coffee RO: http://127.0.0.1:$port/"
