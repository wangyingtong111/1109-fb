#!/usr/bin/env python3
"""Canonical entry point for the ring-index local check.

Run from the repository root::

    python check_ring.py

Exit code 0 means all 160 branches pass, the Lean theorems are certified
without ``sorryAx``, the missing-premise candidate is explicitly UNPROVEN,
and the 12 s / 16 MiB budgets hold.
"""

from ring_index.checker import main

if __name__ == "__main__":
    raise SystemExit(main())
