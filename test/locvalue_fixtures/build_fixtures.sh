#!/usr/bin/env sh
#-------------------------------------------------------------------------------
# Rebuild the DWARF fixtures used by the locvalue tests.
#
# Requires a clang that can target x86_64-linux-gnu and aarch64-linux-gnu (the
# llvm-mingw toolchain in this environment does). Run from the repository
# root. The checked-in .o files are ELF objects so the Python tests stay
# runnable without a compiler present.
#
# This code is in the public domain.
#-------------------------------------------------------------------------------
set -eu

CLANG="${CLANG:-clang}"
HERE="$(dirname "$0")"

# x86-64: split register pieces and empty (optimized-out) pieces.
"$CLANG" --target=x86_64-linux-gnu -O2 -g3 -gdwarf-4 -fno-pie -c \
    "$HERE/split_pair.c" -o "$HERE/split_pair_x64.o"

# AArch64: same source, different register allocation and location ranges.
"$CLANG" --target=aarch64-linux-gnu -O2 -g3 -gdwarf-4 \
    -c "$HERE/split_pair.c" -o "$HERE/split_pair_aarch64.o"

# x86-64 frame-based layout with computed DW_OP_stack_value pieces.
"$CLANG" --target=x86_64-linux-gnu -O1 -g3 -gdwarf-4 \
    -fno-omit-frame-pointer -c "$HERE/frame_pair.c" \
    -o "$HERE/frame_pair_x64.o"

# Big-endian AArch64 to lock in byte-order handling.
"$CLANG" --target=aarch64_be-linux-gnu -O1 -g3 -gdwarf-4 \
    -c "$HERE/frame_pair.c" -o "$HERE/frame_pair_aarch64be.o"

# Additional frame/register spill fixture.
"$CLANG" --target=x86_64-linux-gnu -O1 -g3 -gdwarf-4 \
    -fno-omit-frame-pointer -c "$HERE/spilled.c" \
    -o "$HERE/spilled_x64.o"

echo "fixtures rebuilt in $HERE"
