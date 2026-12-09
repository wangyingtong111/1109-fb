import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import verify_ragged_array_port as verifier


class TestRaggedArrayPort(unittest.TestCase):
  def _run_config(self, config):
    build_dir = TESTS_DIR / "ragged_build" / config["name"]
    _, log = verifier.verify_config(config, str(build_dir))
    self.assertIn("VERIFICATION_PASSED comb", log)
    self.assertIn("VERIFICATION_PASSED port controlled", log)
    self.assertIn("BURST_RSP tag=111", log)

  def test_small_ragged_2x3(self):
    self._run_config(verifier.SMALL)

  def test_wide_ragged_4x8(self):
    self._run_config(verifier.WIDE)


if __name__ == "__main__":
  unittest.main()
