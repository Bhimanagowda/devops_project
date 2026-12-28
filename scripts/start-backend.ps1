$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackendDirectory = Join-Path $ProjectRoot 'backend'

if (-not (Test-Path -LiteralPath $BackendDirectory -PathType Container)) {
    Write-Error "Backend directory not found: $BackendDirectory"
    return
}

$ActivationCandidates = @(
    (Join-Path $ProjectRoot '.venv\Scripts\Activate.ps1'),
    (Join-Path $BackendDirectory '.venv\Scripts\Activate.ps1')
)
$ActivationScript = $ActivationCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1

if (-not $ActivationScript) {
    Write-Error "Windows virtual environment activation script not found. Checked: $($ActivationCandidates -join ', ')"
    return
}

try {
    . $ActivationScript
}
catch {
    Write-Error "Could not activate the virtual environment at '$ActivationScript': $($_.Exception.Message)"
    return
}

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Error "The virtual environment was activated, but python could not be found: $ActivationScript"
    return
}

$BackendEnvFile = Join-Path $BackendDirectory '.env'
$HasDatabaseUrl = -not [string]::IsNullOrWhiteSpace($env:DATABASE_URL)
if (Test-Path -LiteralPath $BackendEnvFile -PathType Leaf) {
    if (-not $HasDatabaseUrl) {
        $HasDatabaseUrl = Select-String -LiteralPath $BackendEnvFile -Pattern '^\s*(?:export\s+)?DATABASE_URL\s*=\s*\S.*$' -Quiet
    }
}

if (-not $HasDatabaseUrl) {
    Write-Error "DATABASE_URL is missing. Add it to '$BackendEnvFile' or set it in this PowerShell session."
    return
}

Write-Host "Project root: $ProjectRoot"
Write-Host "Using virtual environment: $ActivationScript"
Write-Host "Starting Flask backend from: $BackendDirectory"

Push-Location -LiteralPath $BackendDirectory
try {
    & python app.py
}
finally {
    Pop-Location
}
