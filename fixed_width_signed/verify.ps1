# One-command verification for the fixed-width signed-widening task.
# Runs the budgeted candidate checker and the independent Lean certificate check.
# Usage: powershell -ExecutionPolicy Bypass -File fixed_width_signed\verify.ps1
param(
    [string]$LeanBin = ""
)

$ErrorActionPreference = "Stop"
$PackageRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $PackageRoot

$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

Write-Host "== Fixed-width signed widening verification ==" -ForegroundColor Cyan
Write-Host "Package : $PackageRoot"
Write-Host "Python  : $Python"

if ($LeanBin -ne "") {
    $env:LEAN_BIN = $LeanBin
}

& $Python (Join-Path $PackageRoot "tools\step_prover.py") all
$exitCode = $LASTEXITCODE

Write-Host ""
if ($exitCode -eq 0) {
    Write-Host "PASS: all candidate verdicts matched and the Lean certificate is verified." -ForegroundColor Green
    Write-Host "Reports: fixed_width_signed\output\candidate_report.md" -ForegroundColor Green
    Write-Host "Table  : fixed_width_signed\output\bitmap_table.md" -ForegroundColor Green
    Write-Host "Cert   : fixed_width_signed\Cert\FixedWidthCertificate.lean" -ForegroundColor Green
} else {
    Write-Host "FAIL: see fixed_width_signed\output\candidate_report.md and certificate_check.log" -ForegroundColor Red
}
exit $exitCode
