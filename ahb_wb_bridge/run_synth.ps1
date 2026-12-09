# Synthesise the bridge and verify no latches are inferred.
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
New-Item -ItemType Directory -Force -Path "$root/work" | Out-Null

Push-Location $root
try {
	yosys -s synth/synth.ys 2>&1 | Tee-Object -FilePath work/synth.log
} finally {
	Pop-Location
}

# Yosys prints "No latch inferred for ..." for every fully assigned signal.
# A real latch would appear as a "$dlatch" cell / "Latch" count in stat.
$latchCells = Select-String -Path "$root/work/synth.log" -Pattern '\$dlatch|^\s*[1-9]\d*\s+\$?_?DLATCH'
if ($latchCells) {
	Write-Error "Synthesis inferred a latch - see work/synth.log"
	exit 1
}
Write-Host "Synthesis OK: no latches inferred."
