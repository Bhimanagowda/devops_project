$ProjectRoot = Split-Path -Parent $PSScriptRoot
$FrontendDirectory = Join-Path $ProjectRoot 'frontend'

if (-not (Test-Path -LiteralPath $FrontendDirectory -PathType Container)) {
    Write-Error "Frontend directory not found: $FrontendDirectory"
    return
}

$NodeCommand = Get-Command node -ErrorAction SilentlyContinue
if (-not $NodeCommand) {
    Write-Error 'Node.js was not found on PATH. Install Node.js 22 and run this script again.'
    return
}

$NpmCommand = Get-Command npm -ErrorAction SilentlyContinue
if (-not $NpmCommand) {
    Write-Error 'npm was not found on PATH. Install or repair Node.js 22 with npm, then run this script again.'
    return
}

try {
    $NodeVersion = (& $NodeCommand.Source --version 2>&1 | Out-String).Trim()
}
catch {
    Write-Error "Could not read the Node.js version: $($_.Exception.Message)"
    return
}

if ($NodeVersion -notmatch '^v?22(?:\.|$)') {
    Write-Error "Node.js 22 is required; found '$NodeVersion'. Select Node.js 22 in PATH and run this script again. No version will be installed automatically."
    return
}

try {
    $NpmVersion = (& $NpmCommand.Source --version 2>&1 | Out-String).Trim()
}
catch {
    Write-Error "Could not read the npm version: $($_.Exception.Message)"
    return
}

Write-Host "Project root: $ProjectRoot"
Write-Host "Using Node.js $NodeVersion and npm $NpmVersion"
Write-Host "Starting Angular frontend from: $FrontendDirectory"

Push-Location -LiteralPath $FrontendDirectory
try {
    & $NpmCommand.Source start
}
finally {
    Pop-Location
}
