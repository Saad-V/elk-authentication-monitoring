$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $existing = if (Test-Path .env) { Get-Content .env }
    foreach ($name in Get-Content .env.example) {
        if (!$name -or ($existing -match "^$name")) { continue }
        $bytes = New-Object byte[] 32
        $rng.GetBytes($bytes)
        $prefix = if (Test-Path .env) { "`n" } else { '' }
        [IO.File]::AppendAllText("$PSScriptRoot\.env", $prefix + $name + [BitConverter]::ToString($bytes).Replace('-', ''))
    }
} finally { $rng.Dispose() }
