#!/usr/bin/env bash
# Build and run the C++ trial/accept lifetime harness under ASan+UBSan.
#
# Locates the MFEM headers/shared library shipped with the PyMFEM wheel in the
# verification guest (~/gsb-wheels/mfem/external/ser), or honors explicit
# MFEM_INCLUDE / MFEM_LIB / MFEM_PREFIX overrides.  Usage:
#   bash test/cpp/run_asan.sh [path/to/thermal-hotspot-quad.mesh]
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
CXX="${CXX:-g++}"
OUT="${OUT:-/tmp/test_trial_lifetime_asan}"
MESH="${1:-$REPO/data/thermal-hotspot-quad.mesh}"

find_dir() {
  local kind="$1"; shift
  local cand
  for cand in "$@"; do
    [ -n "$cand" ] || continue
    if [ "$kind" = include ] && [ -f "$cand/mfem.hpp" ]; then
      printf '%s' "$cand"; return 0
    fi
    if [ "$kind" = lib ] && [ -f "$cand/libmfem.so" ]; then
      printf '%s' "$cand"; return 0
    fi
  done
  return 1
}

SITE=""
if command -v python3 >/dev/null 2>&1; then
  SITE="$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])' 2>/dev/null || true)"
fi

INC="$(find_dir include \
  "${MFEM_INCLUDE:-}" \
  "${MFEM_PREFIX:-}/include" \
  "$HOME/gsb-wheels/mfem/external/ser/include" \
  "$SITE/mfem/external/ser/include" \
  "/usr/local/include" || true)"
LIB="$(find_dir lib \
  "${MFEM_LIB:-}" \
  "${MFEM_PREFIX:-}/lib" \
  "$HOME/gsb-wheels/mfem/external/ser/lib" \
  "$SITE/mfem/external/ser/lib" \
  "/usr/local/lib" || true)"

if [ -z "$INC" ] || [ -z "$LIB" ]; then
  echo "run_asan: could not locate MFEM headers (mfem.hpp) and libmfem.so" >&2
  echo "set MFEM_INCLUDE and MFEM_LIB (or MFEM_PREFIX) to an MFEM install." >&2
  exit 3
fi
echo "run_asan: INC=$INC"
echo "run_asan: LIB=$LIB"
echo "run_asan: MESH=$MESH"

"$CXX" -std=c++17 -g -O1 \
  -fsanitize=address,undefined -fno-omit-frame-pointer \
  -I"$INC" \
  "$HERE/test_trial_lifetime.cpp" \
  -o "$OUT" \
  -L"$LIB" -lmfem -Wl,-rpath,"$LIB"

ASAN_OPTIONS="${ASAN_OPTIONS:-detect_leaks=1:halt_on_error=1}" \
UBSAN_OPTIONS="${UBSAN_OPTIONS:-print_stacktrace=1:halt_on_error=1}" \
  "$OUT" "$MESH"

echo "run_asan: ASan/UBSan lifetime harness passed"
