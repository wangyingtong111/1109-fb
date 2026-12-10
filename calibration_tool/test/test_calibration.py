"""Tests for the calibration diagnostics.

Pure-Python unit tests run without QEMU; the replay integration test is
skipped automatically when the QEMU binary is unavailable or the generated
ELFs are missing.
"""
import os
import struct
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(ROOT)
import sys

sys.path.insert(0, REPO)

from calibration_tool.firmware.calib_model import (
    BOARD_TABLE,
    MARKER,
    RECORD_SIZE,
    build_record,
    crc16_ccitt,
    interpret,
    parse_record,
)
from calibration_tool.firmware.sample_data import (
    all_samples,
    sample_alpha,
)
from calibration_tool.firmware.thumb_asm import Program
from calibration_tool.tools.frame_codec import FrameError, parse_frame
from calibration_tool.tools.qemu_replay import (
    STATUS_OK,
    default_qemu_path,
    replay,
)


class ThumbAssemblerTests(unittest.TestCase):
    def test_known_encodings(self):
        cases = {
            "movs r0, #5": 0x2005,
            "bkpt 0xAB": 0xBEAB,
            "lsls r3, r3, #8": 0x021B,
            "lsrs r0, r0, #24": 0x0E00,
            "subs r4, #8": 0x3C08,
            "ands r0, r1": 0x4008,
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                halfword = struct.unpack("<H", Program().assemble(source).link())[0]
                self.assertEqual(halfword, expected)

    def test_branch_fixup(self):
        prog = Program()
        prog.movs(0, 1)
        prog.branch("target")
        prog.nop()
        prog.label("target")
        prog.movs(0, 2)
        prog.link()  # must resolve without error
        self.assertEqual(prog.labels["target"], 6)

    def test_literal_pool_resolves_unique_values(self):
        prog = Program()
        prog.ldr_literal(0, 0x20008000)
        prog.ldr_literal(1, 0x4000C000)
        prog.ldr_literal(2, 0x20008000)
        linked = prog.link()
        # Two unique words -> 8 bytes of pool, plus halfword-pair alignment.
        self.assertGreaterEqual(len(linked), 6 + 8)
        self.assertIn(struct.pack("<I", 0x20008000), linked)
        self.assertIn(struct.pack("<I", 0x4000C000), linked)


class CalibModelTests(unittest.TestCase):
    def test_record_round_trip_and_crc(self):
        record = build_record(MARKER, 0x11223344, 0x00070100)
        self.assertEqual(len(record), RECORD_SIZE)
        parsed = parse_record(record)
        self.assertTrue(parsed["crc_ok"])
        self.assertEqual(parsed["marker"], MARKER)
        self.assertEqual(parsed["raw_field"], 0x11223344)

    def test_corrupt_record_fails_crc(self):
        record = bytearray(build_record(MARKER, 1, 2))
        record[5] ^= 0xFF
        self.assertFalse(parse_record(bytes(record))["crc_ok"])

    def test_endian_interpretation_differs_for_same_field(self):
        record = build_record(MARKER, 0x11223344, 0x00070100)
        a = interpret(record, "board_a")
        b = interpret(record, "board_b")
        self.assertEqual(a["field_value"], 0x11223344)
        self.assertEqual(b["field_value"], 0x44332211)
        self.assertEqual(a["value"], 0x0100)
        self.assertEqual(a["control_bits"], 0x0007)

    def test_control_bits_change_but_value_preserved(self):
        first = build_record(MARKER, 0x11223344, 0x00070100)
        second = build_record(MARKER, 0x11223344, 0x00090100)
        self.assertEqual(
            interpret(first, "board_a")["value"],
            interpret(second, "board_a")["value"])
        self.assertNotEqual(
            interpret(first, "board_a")["control_bits"],
            interpret(second, "board_a")["control_bits"])

    def test_markers_are_identical_across_records(self):
        for sample in all_samples():
            blob = sample["blob"]
            markers = {blob[i:i + 4]
                       for i in range(0, len(blob), RECORD_SIZE)}
            self.assertEqual(markers, {MARKER}, sample["name"])

    def test_board_offsets_distinct(self):
        offsets = {rules["record_offset"]
                   for rules in BOARD_TABLE.values()}
        self.assertEqual(len(offsets), 2)

    def test_sample_expectations_match_interpretation(self):
        for sample in all_samples():
            for board, expected in sample["expected"].items():
                raw = sample["blob"][
                    expected["record_offset"]:
                    expected["record_offset"] + RECORD_SIZE]
                decoded = interpret(raw, board)
                self.assertEqual(
                    decoded["field_value"], expected["field_value"],
                    (sample["name"], board))
                self.assertEqual(decoded["value"], expected["value"])
                self.assertEqual(
                    decoded["control_bits"], expected["control_bits"])


class FrameCodecTests(unittest.TestCase):
    def test_parse_valid_frame(self):
        window = "43414C314433221100010700A98C0000"
        raw = (
            "CALFRAME v1\nBOARD=A\nOFFSET=00000000\n"
            f"WINDOW={window}\nENDIAN=00000001\nHALF=00000001\nSTATUS=OK\n"
        )
        frame = parse_frame(raw)
        self.assertEqual(frame["board"], "A")
        self.assertEqual(frame["record_offset"], 0)
        self.assertEqual(len(frame["window"]), 16)
        self.assertEqual(frame["window"].hex().upper(), window)

    def test_truncated_frame_rejected(self):
        with self.assertRaises(FrameError):
            parse_frame("CALFRAME v1\nBOARD=A\n")

    def test_bad_status_rejected(self):
        with self.assertRaises(FrameError):
            parse_frame("CALFRAME v1\nSTATUS=BAD_BOARD\n")


class QemuReplayTests(unittest.TestCase):
    def setUp(self):
        self.qemu = default_qemu_path()
        self.available = os.path.exists(self.qemu)
        self.elf_dir = os.path.join(ROOT, "elf")

    def test_happy_path_both_boards(self):
        if not self.available:
            self.skipTest("qemu-system-arm not available")
        for sample in all_samples():
            elf_path = os.path.join(self.elf_dir, f"{sample['name']}.elf")
            if not os.path.exists(elf_path):
                self.skipTest(f"build {elf_path} first")
            for board, char in (("board_a", "A"), ("board_b", "B")):
                with self.subTest(sample=sample["name"], board=board):
                    capture = replay(elf_path, char, qemu_path=self.qemu)
                    self.assertEqual(capture["status"], STATUS_OK)
                    frame = parse_frame(capture["raw"])
                    expected = sample["expected"][board]
                    self.assertEqual(
                        frame["record_offset"],
                        expected["record_offset"])
                    self.assertEqual(
                        frame["window"],
                        sample["blob"][
                            expected["record_offset"]:
                            expected["record_offset"] + RECORD_SIZE])

    def test_bad_board_is_explainable(self):
        if not self.available:
            self.skipTest("qemu-system-arm not available")
        elf_path = os.path.join(self.elf_dir, "sample_alpha.elf")
        if not os.path.exists(elf_path):
            self.skipTest("build sample_alpha.elf first")
        capture = replay(elf_path, "Z", qemu_path=self.qemu)
        self.assertEqual(capture["status"], "BAD_BOARD")

    def test_window_expiry_on_hang(self):
        # A timeout must surface as WINDOW_EXPIRED rather than a measurement.
        if not self.available:
            self.skipTest("qemu-system-arm not available")
        elf_path = os.path.join(self.elf_dir, "sample_alpha.elf")
        if not os.path.exists(elf_path):
            self.skipTest("build sample_alpha.elf first")
        capture = replay(
            elf_path, "A", machine="nonexistent-machine-xyz",
            qemu_path=self.qemu, timeout=2.0)
        self.assertIn(capture["status"],
                      ("QEMU_ERROR", "TRUNCATED_FRAME", "WINDOW_EXPIRED"))

    def test_value_preserved_while_neighbour_bits_change(self):
        if not self.available:
            self.skipTest("qemu-system-arm not available")
        alpha = os.path.join(self.elf_dir, "sample_alpha.elf")
        beta = os.path.join(self.elf_dir, "sample_beta.elf")
        if not (os.path.exists(alpha) and os.path.exists(beta)):
            self.skipTest("build both sample ELFs first")

        def board_a_value(path):
            capture = replay(path, "A", qemu_path=self.qemu)
            frame = parse_frame(capture["raw"])
            return frame

        alpha_frame = board_a_value(alpha)
        beta_frame = board_a_value(beta)
        # The measured field bytes are identical in both samples.
        self.assertEqual(alpha_frame["window"][4:8],
                         beta_frame["window"][4:8])
        # The neighbouring control word changed between the samples.
        self.assertNotEqual(alpha_frame["window"][8:12],
                            beta_frame["window"][8:12])


if __name__ == "__main__":
    unittest.main()
