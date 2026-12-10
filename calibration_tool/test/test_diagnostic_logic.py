"""Tests for the diagnostic's refusal logic and observation-window states."""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(ROOT)
sys.path.insert(0, REPO)

from calibration_tool.firmware.sample_data import sample_alpha
from calibration_tool.tools import calibration_diagnose as diag
from calibration_tool.tools.qemu_replay import (
    STATUS_TRUNCATED_FRAME,
    STATUS_WINDOW_EXPIRED,
)


def make_capture(status, raw=b"", detail=None):
    capture = {
        "status": status,
        "machine": "lm3s6965evb",
        "board": "A",
        "raw": raw,
        "returncode": 1,
        "stderr": "",
    }
    if detail:
        capture["detail"] = detail
    return capture


class DiagnosticLogicTests(unittest.TestCase):
    def setUp(self):
        self.elf = os.path.join(ROOT, "elf", "sample_alpha.elf")
        if not os.path.exists(self.elf):
            self.skipTest("build sample_alpha.elf first")

    def test_window_expired_yields_no_conclusion(self):
        with mock.patch.object(diag, "replay") as replay_mock:
            replay_mock.return_value = make_capture(
                STATUS_WINDOW_EXPIRED,
                detail="observation window closed before SYS_EXIT")
            result = diag.diagnose_one(
                self.elf, "board_a", "lm3s6965evb", None, 8.0)
        self.assertEqual(result["conclusion"], "NO_CONCLUSION")
        self.assertIn("window", result["explanation"].lower())

    def test_truncated_frame_yields_no_conclusion(self):
        with mock.patch.object(diag, "replay") as replay_mock:
            replay_mock.return_value = make_capture(
                STATUS_TRUNCATED_FRAME, b"CALFRAME v1\nBOARD=A\n",
                detail="frame started but no terminal status was received")
            result = diag.diagnose_one(
                self.elf, "board_a", "lm3s6965evb", None, 8.0)
        self.assertEqual(result["conclusion"], "NO_CONCLUSION")

    def test_wrong_offset_refused_even_with_matching_marker(self):
        # Every record shares the CAL1 marker, so a first-match scan would
        # pick offset 0. A frame that reports a different offset must be
        # rejected rather than silently interpreted.
        sample = sample_alpha()
        decoy_record = sample["blob"][16:32]      # board B's record
        frame_bytes = (
            "CALFRAME v1\n"
            "BOARD=A\n"
            "OFFSET=00000010\n"
            f"WINDOW={decoy_record.hex().upper()}\n"
            "ENDIAN=00000001\n"
            "HALF=00000001\n"
            "STATUS=OK\n"
        ).encode("ascii")
        with mock.patch.object(diag, "replay") as replay_mock:
            replay_mock.return_value = make_capture("OK", frame_bytes)
            result = diag.diagnose_one(
                self.elf, "board_a", "lm3s6965evb", None, 8.0)
        self.assertEqual(result["conclusion"], "NO_CONCLUSION")
        self.assertFalse(result["access_proof"]["offset_match"])
        self.assertNotIn("measurement", result)

    def test_correct_observation_is_concluded(self):
        sample = sample_alpha()
        record = sample["blob"][0:16]
        frame_bytes = (
            "CALFRAME v1\n"
            "BOARD=A\n"
            "OFFSET=00000000\n"
            f"WINDOW={record.hex().upper()}\n"
            "ENDIAN=00000001\n"
            "HALF=00000001\n"
            "STATUS=OK\n"
        ).encode("ascii")
        with mock.patch.object(diag, "replay") as replay_mock:
            replay_mock.return_value = make_capture("OK", frame_bytes)
            result = diag.diagnose_one(
                self.elf, "board_a", "lm3s6965evb", None, 8.0)
        self.assertEqual(result["conclusion"], "OBSERVED")
        self.assertTrue(result["access_proof"]["offset_match"])
        self.assertEqual(result["measurement"]["marker"], "CAL1")


if __name__ == "__main__":
    unittest.main()
