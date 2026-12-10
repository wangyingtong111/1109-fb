import sys
from pathlib import Path

# Make the in-tree ``dual_channel`` package importable without installing it.
WORK_ROOT = Path(__file__).resolve().parents[1]
if str(WORK_ROOT) not in sys.path:
    sys.path.insert(0, str(WORK_ROOT))
