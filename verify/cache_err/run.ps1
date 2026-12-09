# Regenerate the cache Verilog, run the waveform testbench, and audit latches.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = if (Test-Path "../../.venv/Scripts/python.exe") {
    "../../.venv/Scripts/python.exe" } else { "python" }

& $python generate_verilog.py
if ($LASTEXITCODE -ne 0) { throw "generate_verilog.py failed" }
iverilog -g2012 -o sim.vvp cache_top.v tb_cache_err.v
if ($LASTEXITCODE -ne 0) { throw "iverilog failed" }
vvp sim.vvp
if ($LASTEXITCODE -ne 0) { throw "Verilog testbench failed" }
yosys -s synth_check.ys
if ($LASTEXITCODE -ne 0) { throw "Yosys latch check failed" }
Write-Output "run.ps1: simulation and latch check completed"
