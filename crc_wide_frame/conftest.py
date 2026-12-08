import sys
from pathlib import Path

REF_DIR = Path(__file__).parent / "ref"
if str(REF_DIR) not in sys.path:
    sys.path.insert(0, str(REF_DIR))
