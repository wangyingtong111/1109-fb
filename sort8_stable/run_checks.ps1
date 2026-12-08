$ErrorActionPreference = 'Stop'

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$WorkspaceRoot = Resolve-Path (Join-Path $ScriptDir '..')
$Python = Join-Path $WorkspaceRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) {
    $Python = (Get-Command python.exe -ErrorAction Stop).Source
}

$ToolBin = 'E:\GSB\lowlevel-formal-20261209\tools\cad\oss-cad-suite\bin'
if (Test-Path $ToolBin) {
    $env:PATH = "$ToolBin;$env:PATH"
}

Push-Location $ScriptDir
try {
    & $Python -B (Join-Path $ScriptDir 'verify_sort8.py')
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
