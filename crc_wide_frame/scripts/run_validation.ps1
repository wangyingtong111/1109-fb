[CmdletBinding()]
param(
    [switch]$SkipSynth
)

$ErrorActionPreference = "Stop"
$PackageDir = Split-Path $PSScriptRoot -Parent
$RepoRoot = Split-Path $PackageDir -Parent
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    $Python = (Get-Command python.exe -ErrorAction Stop).Source
}

$pythonArguments = @((Join-Path $PSScriptRoot "run_validation.py"))
if ($SkipSynth) {
    $pythonArguments += "--skip-synth"
}

& $Python @pythonArguments
exit $LASTEXITCODE
