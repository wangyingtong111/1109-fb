# Build the native Schwarz kernels in two flavours:
#   1. schwarz_native.dll        - plain build, loaded by Python via ctypes
#   2. schwarz_native_asan.dll   - AddressSanitizer build, audited standalone
#   3. native_selftest.exe       - ASan driver exercising every kernel
# The split is required because the ASan runtime intercepts malloc/free and
# conflicts with the OpenBLAS custom allocator inside the Python process.
param(
    [string]$LlvmBin = "E:\GSB\lowlevel-formal-20261209\tools\llvm\llvm-mingw-20261202-ucrt-x86_64\bin"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$build = Join-Path $root "build"
New-Item -ItemType Directory -Force -Path $build | Out-Null

$env:Path = "$LlvmBin;$env:Path"
$source = Join-Path $root "native\schwarz_native.c"
$selftest = Join-Path $root "native\native_selftest.c"

& clang -O2 -g -Wall -Wextra -shared -o (Join-Path $build "schwarz_native.dll") $source
if ($LASTEXITCODE -ne 0) { throw "plain native build failed" }

& clang -O1 -g -Wall -Wextra -fsanitize=address -shared `
    -o (Join-Path $build "schwarz_native_asan.dll") $source
if ($LASTEXITCODE -ne 0) { throw "ASan DLL build failed" }

& clang -O1 -g -Wall -Wextra -fsanitize=address `
    -o (Join-Path $build "native_selftest.exe") $selftest -lm
if ($LASTEXITCODE -ne 0) { throw "ASan self-test build failed" }

& clang -O1 -g -fsanitize=address `
    -o (Join-Path $build "asan_probe.exe") (Join-Path $root "native\asan_probe.c")
if ($LASTEXITCODE -ne 0) { throw "ASan probe build failed" }

foreach ($runtime in @(
    "libclang_rt.asan_dynamic-x86_64.dll",
    "libc++.dll",
    "libunwind.dll",
    "libwinpthread-1.dll"
)) {
    Copy-Item (Join-Path $LlvmBin $runtime) $build -Force
}
Write-Host "built plain DLL, ASan DLL and ASan self-test in $build"
