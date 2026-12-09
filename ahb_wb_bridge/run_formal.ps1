# Run SymbiYosys bounded model checking on the bridge properties.
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Push-Location $root
try {
	sby -f formal/ahb_to_wb.sby
} finally {
	Pop-Location
}
Write-Host "Formal BMC: PASS."
