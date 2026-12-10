"""Thin Alectryon CLI entry point with the sandbox Coq driver registered."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sandbox_driver import register

register()

from alectryon.cli import main

if __name__ == "__main__":
    sys.exit(main())
