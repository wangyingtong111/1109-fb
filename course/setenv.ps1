# Setup for driving Rocq/SerAPI through Alectryon on this machine.
#
# The Rocq 8.20 Windows build resolves absolute COQLIB paths incorrectly when
# the prover is launched as a subprocess: an absolute library directory gets
# concatenated onto the current working directory, so the standard library
# cannot be found ("Cannot find a physical path bound to logical path
# Prelude with prefix Coq.").  Pointing COQLIB/COQCORELIB at *relative*
# directories (relative to the repository root) sidesteps that bug.  Dot-source
# this file from the repository root before running Alectryon:
#
#     . .\course\setenv.ps1

$repoRootItem = Get-Item (Join-Path $PSScriptRoot "..")
$repoRoot = $repoRootItem.FullName

# Use the F: toolchain: relative COQLIB paths only work when the library and
# the working directory live on the same drive.  The prover subprocess can read
# this directory even though the interactive shell cannot list it.
$script:rocqRoot = "F:\GSB\batches\lowlevel-formal-20261209\tools\rocq"

function Get-RelativePath {
    param([string]$From, [string]$To)
    $origin = New-Object Uri ($From.TrimEnd('\') + "\")
    $target = New-Object Uri ($To.TrimEnd('\') + "\")
    $relative = $origin.MakeRelativeUri($target)
    return [Uri]::UnescapeDataString($relative.ToString()).Replace('/', '\').TrimEnd('\')
}

$env:PATH = (Join-Path $script:rocqRoot "bin") + [IO.Path]::PathSeparator + $env:PATH
$env:COQLIB = Get-RelativePath -From $repoRoot -To (Join-Path $script:rocqRoot "lib\coq")
$env:COQCORELIB = Get-RelativePath -From $repoRoot -To (Join-Path $script:rocqRoot "lib\coq-core")

if ($env:COQLIB -match '^[A-Za-z]:') {
    throw "COQLIB must be relative, but got: $env:COQLIB"
}

Write-Host ("Rocq bin : " + (Join-Path $script:rocqRoot "bin"))
Write-Host "COQLIB   : $env:COQLIB"
Write-Host "COQCORE  : $env:COQCORELIB"
