# Build and run the self-checking simulation and the pipeline test.
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
New-Item -ItemType Directory -Force -Path "$root/work" | Out-Null

Write-Host "== Compiling main testbench =="
iverilog -g2012 -Wall -o "$root/work/sim.vvp" `
	"$root/rtl/ahb_to_wb.v" `
	"$root/tb/wb_small_slave.v" `
	"$root/tb/ahb_master_bfm.v" `
	"$root/tb/tb_ahb_to_wb.v"

Write-Host "== Running main testbench (VCD dump) =="
vvp "$root/work/sim.vvp" +DUMP

Write-Host "== Compiling pipeline test =="
iverilog -g2012 -Wall -o "$root/work/pipe.vvp" `
	"$root/rtl/ahb_to_wb.v" `
	"$root/tb/wb_small_slave.v" `
	"$root/tb/ahb_master_bfm.v" `
	"$root/tb/tb_pipeline.v"

Write-Host "== Running pipeline test =="
vvp "$root/work/pipe.vvp"
