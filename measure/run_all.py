"""One-shot pipeline: build firmware images, run them in QEMU, and report."""

from __future__ import annotations

import pathlib
import subprocess
import sys

MEASURE = pathlib.Path(__file__).resolve().parent
PYTHON = sys.executable


def main() -> int:
    steps = [
        [PYTHON, str(MEASURE / "tools" / "build_firmware.py")],
        [PYTHON, str(MEASURE / "tools" / "run_variants.py")],
        [PYTHON, str(MEASURE / "tools" / "report.py")],
        [PYTHON, str(MEASURE / "tools" / "measure_overhead.py")],
    ]
    for cmd in steps:
        print(f"\n$ {' '.join(pathlib.Path(part).name if i else part for i, part in enumerate(cmd))}")
        result = subprocess.run(cmd)
        if result.returncode != 0:
            return result.returncode
    print("\nPipeline complete. Reports are in measure/reports/.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
