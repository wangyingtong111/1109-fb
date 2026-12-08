#!/usr/bin/env python
"""One-click entry point for the question-74923 thermal reuse evidence.

Run with the prepared virtualenv Python, for example::

    .venv\\Scripts\\python.exe run_thermal_demo.py all

All quantitative gates from the task are evaluated and written to
``results/thermal_report.json``; the process exits non-zero if any gate
fails.  See ``README_THERMAL_REUSE.md`` for the requirement-to-evidence
map and the pytest suite in ``tests/test_thermal_reuse.py``.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from thermal_reuse.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
