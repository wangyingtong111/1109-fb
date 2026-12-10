"""Calibration blob layout and board-specific interpretation rules.

The ELF carries a small fixed calibration section instead of a full address
space image. Every record is 16 bytes::

    offset 0..3   marker            four printable ASCII bytes
    offset 4..7   raw_field         32-bit word holding the measured value
    offset 8..11  control_word      neighbouring control bits + a copy path
    offset 12..15 crc16 + reserved  integrity check over bytes 0..11

Two board configurations read the *same* bytes but apply different rules:

* ``board_a`` interprets ``raw_field`` little-endian and masks the low 16 bits
  of ``control_word`` for the value, keeping the high 16 bits as control bits.
* ``board_b`` byte-swaps ``raw_field`` and masks the high 16 bits of
  ``control_word`` down into the value, keeping the low 16 bits as controls.

The two sample ELFs deliberately place identical markers in several records so
that a first-match search returns the wrong record; only the board table's
explicit offset disambiguates them.
"""
import struct

MARKER = b"CAL1"
RECORD_SIZE = 16
WINDOW_SIZE = RECORD_SIZE

# Board table entry: board id -> (record offset within .calib, endian mode,
# control-word half select). The endian mode is intentionally independent of
# the ELF's file-level EI_DATA byte order.
BOARD_TABLE = {
    "board_a": {
        "record_offset": 0,
        "field_endian": "little",
        "value_half": "low",
    },
    "board_b": {
        "record_offset": 16,
        "field_endian": "big",
        "value_half": "high",
    },
}


def crc16_ccitt(data, crc=0xFFFF):
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def build_record(marker, raw_field, control_word):
    """Pack one 16-byte record, computing its CRC-16 over bytes 0..11."""
    body = (
        bytes(marker).ljust(4, b"\x00")[:4]
        + struct.pack("<I", raw_field & 0xFFFFFFFF)
        + struct.pack("<I", control_word & 0xFFFFFFFF)
    )
    crc = crc16_ccitt(body)
    return body + struct.pack("<H", crc) + b"\x00\x00"


def parse_record(raw):
    if len(raw) != RECORD_SIZE:
        raise ValueError(f"record must be {RECORD_SIZE} bytes, got {len(raw)}")
    marker = bytes(raw[0:4])
    raw_field = struct.unpack("<I", raw[4:8])[0]
    control_word = struct.unpack("<I", raw[8:12])[0]
    stored_crc = struct.unpack("<H", raw[12:14])[0]
    computed_crc = crc16_ccitt(raw[0:12])
    return {
        "marker": marker,
        "raw_field": raw_field,
        "control_word": control_word,
        "crc_ok": stored_crc == computed_crc,
        "stored_crc": stored_crc,
        "computed_crc": computed_crc,
    }


def interpret(raw, board):
    """Apply a board's rules to a freshly read 16-byte window.

    Returns the printable marker, the configuration-specific value and the
    neighbouring control bits as separate observations, so an adjacent control
    word can never be folded into the measured value.
    """
    record = parse_record(raw)
    rules = BOARD_TABLE[board]

    field_bytes = struct.pack("<I", record["raw_field"])
    if rules["field_endian"] == "little":
        field_value = struct.unpack("<I", field_bytes)[0]
    else:
        field_value = struct.unpack(">I", field_bytes)[0]

    word = record["control_word"]
    if rules["value_half"] == "low":
        value = word & 0xFFFF
        controls = (word >> 16) & 0xFFFF
    else:
        value = (word >> 16) & 0xFFFF
        controls = word & 0xFFFF

    return {
        "board": board,
        "marker": record["marker"],
        "field_endian": rules["field_endian"],
        "raw_field": record["raw_field"],
        "field_value": field_value,
        "control_word": word,
        "value": value,
        "control_bits": controls,
        "crc_ok": record["crc_ok"],
    }
