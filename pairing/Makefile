# Offline-friendly build for the segment pairing formalization.
# `lake build` works in a normal Lean/elan environment. In restricted
# sandboxes where lake cannot resolve its toolchain root, the `lean`
# targets below compile the same sources directly.

.PHONY: all build examples clean

all: build examples

build:
	lean -o Pairing/SegmentPairing.olean Pairing/SegmentPairing.lean

examples: build
	LEAN_PATH=. lean Pairing/Examples.lean

clean:
	rm -f Pairing/*.olean Pairing/*.ilean Pairing/*.c
