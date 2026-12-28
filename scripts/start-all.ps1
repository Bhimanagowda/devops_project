$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackendScript = Join-Path $PSScriptRoot 'start-backend.ps1'
$FrontendScript = Join-Path $PSScriptRoot 'start-frontend.ps1'

foreach ($ScriptPath in @($BackendScript, $FrontendScript)) {
    if (-not (Test-Path -LiteralPath $ScriptPath -PathType Leaf)) {
        Write-Error "Startup script not found: $ScriptPath"
        return
    }
}

if ($PSVersionTable.PSEdition -eq 'Core') {
    $PowerShellExecutable = Join-Path $PSHOME 'pwsh.exe'
}
else {
    $PowerShellExecutable = Join-Path $PSHOME 'powershell.exe'
}

if (-not (Test-Path -LiteralPath $PowerShellExecutable -PathType Leaf)) {
    Write-Error "PowerShell executable not found: $PowerShellExecutable"
    return
}

Write-Host "Project root: $ProjectRoot"
Write-Host 'Opening the backend and frontend in separate PowerShell windows.'

$BackendArguments = '-NoExit -ExecutionPolicy Bypass -File "{0}"' -f $BackendScript
$FrontendArguments = '-NoExit -ExecutionPolicy Bypass -File "{0}"' -f $FrontendScript

Start-Process -FilePath $PowerShellExecutable -ArgumentList $BackendArguments -WorkingDirectory $ProjectRoot -WindowStyle Normal
Start-Process -FilePath $PowerShellExecutable -ArgumentList $FrontendArguments -WorkingDirectory $ProjectRoot -WindowStyle Normal
