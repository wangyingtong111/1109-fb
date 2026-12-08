#!/usr/bin/env python3
"""Python entry point for the orientation-aware H(div) face-flux audit.

Examples:
    python run_face_flux_audit.py all
    python run_face_flux_audit.py audit --output-dir results/local
    python run_face_flux_audit.py asan
    python run_face_flux_audit.py memory
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from face_flux_audit.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
