"""The two hex-checkable calibration sample sets.

Each sample is a small calibration section holding several 16-byte records
that begin with the *same* printable marker ``CAL1``. The board table stores
explicit offsets, so identical markers can never collapse into a first-match
guess.

The pair covers the three required contrasts:

* ``sample_alpha`` - the two boards read records at different offsets and the
  same raw field is decoded little-endian by board A but byte-swapped by B.
* ``sample_beta`` - a neighbouring control word changes while the measured
  value stays constant, proving control bits are reported separately.
"""
import struct

from .calib_model import BOARD_TABLE, MARKER, build_record

# endian mode / half-select words stored in the firmware board table.
MODE_LITTLE = 1
MODE_BIG = 2
HALF_LOW = 1
HALF_HIGH = 2


def board_rows():
    """Board table rows: record offset, endian mode, control-half select."""
    a = BOARD_TABLE["board_a"]
    b = BOARD_TABLE["board_b"]
    return [
        [a["record_offset"], MODE_LITTLE, HALF_LOW],
        [b["record_offset"], MODE_BIG, HALF_HIGH],
    ]


def sample_alpha():
    """Offset change + same raw field decoded under two endian rules.

    Board A reads record 0 (offset 0); board B reads record 1 (offset 16).
    The raw field 0x11223344 decodes to 0x11223344 (LE) vs 0x44332211 (BE).
    """
    shared_field = 0x11223344
    record_a = build_record(MARKER, shared_field, 0x00070100)
    record_b = build_record(MARKER, shared_field, 0x02000100)
    # A third decoy record with the same marker to punish first-match scans.
    decoy = build_record(MARKER, 0xDEADBEEF, 0xFFFF0000)
    return {
        "name": "sample_alpha",
        "blob": record_a + record_b + decoy,
        "expected": {
            "board_a": {
                "record_offset": 0,
                "field_value": 0x11223344,
                "value": 0x0100,
                "control_bits": 0x0007,
            },
            "board_b": {
                "record_offset": 16,
                "field_value": 0x44332211,
                "value": 0x0200,
                "control_bits": 0x0100,
            },
        },
    }


def sample_beta():
    """Control bits move but the measured value is unchanged.

    Both boards read a record whose raw field is identical to alpha's, while
    the neighbouring control word flips its high half. The reported value must
    stay 0x0100 for board A and the control-bit observation must differ.
    """
    shared_field = 0x11223344
    record_a = build_record(MARKER, shared_field, 0x00090100)
    record_b = build_record(MARKER, shared_field, 0x03000100)
    decoy = build_record(MARKER, 0xCAFEBABE, 0x0000FFFF)
    return {
        "name": "sample_beta",
        "blob": record_a + record_b + decoy,
        "expected": {
            "board_a": {
                "record_offset": 0,
                "field_value": 0x11223344,
                "value": 0x0100,
                "control_bits": 0x0009,
            },
            "board_b": {
                "record_offset": 16,
                "field_value": 0x44332211,
                "value": 0x0300,
                "control_bits": 0x0100,
            },
        },
    }


def all_samples():
    return [sample_alpha(), sample_beta()]
