"""Independent software CRC reference for the wide-frame RTL.

The module deliberately has no dependency on the Verilog implementation.
It provides two independently organized implementations:

* :func:`crc_bitwise` follows the Williams/MSB-first register definition and
  is useful for cycle-level state alignment;
* :func:`crc_table` uses byte lookup tables and conventional reflected/
  non-reflected processing order.

The selected parameters are existing RevEng catalogue entries also present in
the Amaranth CRC catalogue.  ``known_check_123456789`` is the catalogue check
value for the ASCII string ``"123456789"``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence


@dataclass(frozen=True)
class CrcConfig:
    key: str
    display_name: str
    width: int
    polynomial: int
    initial: int
    reflect_input: bool
    reflect_output: bool
    xor_output: int
    catalog_name: str
    known_check_123456789: int

    @property
    def mask(self) -> int:
        return (1 << self.width) - 1

    def reflect(self, value: int, width: int | None = None) -> int:
        width = self.width if width is None else width
        return reflect_bits(value, width)


CONFIGS: dict[str, CrcConfig] = {
    "crc16_arc": CrcConfig(
        key="crc16_arc",
        display_name="CRC-16/ARC (reflected)",
        width=16,
        polynomial=0x8005,
        initial=0x0000,
        reflect_input=True,
        reflect_output=True,
        xor_output=0x0000,
        catalog_name="CRC16_ARC",
        known_check_123456789=0xBB3D,
    ),
    "crc16_ccitt_false": CrcConfig(
        key="crc16_ccitt_false",
        display_name="CRC-16/IBM-3740 / CCITT-FALSE (non-reflected)",
        width=16,
        polynomial=0x1021,
        initial=0xFFFF,
        reflect_input=False,
        reflect_output=False,
        xor_output=0x0000,
        catalog_name="CRC16_IBM_3740",
        known_check_123456789=0x29B1,
    ),
}


def reflect_bits(value: int, width: int) -> int:
    """Return the bit reversal of a ``width``-bit integer."""
    result = 0
    for index in range(width):
        if (value >> index) & 1:
            result |= 1 << (width - 1 - index)
    return result


def crc_bitwise(config: CrcConfig, payload: Sequence[int]) -> int:
    """Compute the framed CRC using one byte and eight bit steps at a time."""
    width = config.width
    mask = config.mask
    top_bit = 1 << (width - 1)
    crc = config.initial & mask

    for payload_byte in payload:
        byte_value = payload_byte & 0xFF
        if config.reflect_input:
            byte_value = reflect_bits(byte_value, 8)

        crc ^= byte_value << (width - 8)
        crc &= mask

        for _ in range(8):
            if crc & top_bit:
                crc = ((crc << 1) ^ config.polynomial) & mask
            else:
                crc = (crc << 1) & mask

    if config.reflect_output:
        crc = reflect_bits(crc, width)
    return (crc ^ config.xor_output) & mask


def _msb_byte_table(polynomial: int, width: int) -> list[int]:
    table: list[int] = []
    top_bit = 1 << (width - 1)
    mask = (1 << width) - 1
    for index in range(256):
        crc = index << (width - 8)
        for _ in range(8):
            if crc & top_bit:
                crc = ((crc << 1) ^ polynomial) & mask
            else:
                crc = (crc << 1) & mask
        table.append(crc)
    return table


def _lsb_byte_table(reflected_polynomial: int, width: int) -> list[int]:
    table: list[int] = []
    mask = (1 << width) - 1
    for index in range(256):
        crc = index
        for _ in range(8):
            if crc & 1:
                crc = ((crc >> 1) ^ reflected_polynomial) & mask
            else:
                crc >>= 1
        table.append(crc)
    return table


def crc_table(config: CrcConfig, payload: Sequence[int]) -> int:
    """Compute the CRC with a table-driven conventional implementation."""
    width = config.width
    mask = config.mask

    if not config.reflect_input:
        table = _msb_byte_table(config.polynomial, width)
        crc = config.initial & mask
        for payload_byte in payload:
            byte_value = payload_byte & 0xFF
            index = ((crc >> (width - 8)) ^ byte_value) & 0xFF
            crc = ((crc << 8) & mask) ^ table[index]
        if config.reflect_output:
            crc = reflect_bits(crc, width)
        return (crc ^ config.xor_output) & mask

    reflected_poly = reflect_bits(config.polynomial, width)
    table = _lsb_byte_table(reflected_poly, width)
    crc = config.initial & mask
    for payload_byte in payload:
        byte_value = payload_byte & 0xFF
        crc ^= byte_value
        index = crc & 0xFF
        crc = ((crc >> 8) ^ table[index]) & mask

    # In the reflected convention the LSB-first register is already in the
    # bit order produced by reflecting the MSB-first Williams register.  The
    # catalogue's reflect_output is therefore represented by that ordering.
    if not config.reflect_output:
        crc = reflect_bits(crc, width)
    return (crc ^ config.xor_output) & mask


def check_reference_implementations() -> None:
    sample = b"123456789"
    for config in CONFIGS.values():
        bitwise_value = crc_bitwise(config, sample)
        table_value = crc_table(config, sample)
        expected = config.known_check_123456789
        if bitwise_value != expected:
            raise AssertionError(
                f"{config.key}: bitwise CRC {bitwise_value:04X} != catalogue "
                f"{expected:04X}"
            )
        if table_value != expected:
            raise AssertionError(
                f"{config.key}: table CRC {table_value:04X} != catalogue "
                f"{expected:04X}"
            )


def pack_lane_word(payload: Sequence[int], offset: int,
                   data_bytes: int = 4) -> tuple[int, int]:
    """Pack payload bytes into low-to-high byte lanes.

    Returns the packed 32-bit word and the number of valid lanes.  Bytes above
    the end of the frame are not placed in the word.
    """
    word = 0
    valid_count = 0
    for lane in range(data_bytes):
        source_index = offset + lane
        if source_index >= len(payload):
            break
        word |= (payload[source_index] & 0xFF) << (8 * lane)
        valid_count += 1
    return word, valid_count


def pack_command(*, valid: bool = False, start: bool = False,
                 last: bool = False, empty: bool = False,
                 result_ready: bool = False, frame_id: int = 0,
                 tail_bytes: int = 0, data: int = 0) -> int:
    """Pack one 64-bit testbench cycle command.

    Bit layout::

      [0]      s_valid
      [1]      s_start
      [2]      s_last
      [3]      s_empty
      [4]      m_result_ready
      [15:8]   frame id
      [18:16]  tail byte count
      [63:32]  32-bit data word
    """
    command = 0
    command |= 1 << 0 if valid else 0
    command |= 1 << 1 if start else 0
    command |= 1 << 2 if last else 0
    command |= 1 << 3 if empty else 0
    command |= 1 << 4 if result_ready else 0
    command |= (frame_id & 0xFF) << 8
    command |= (tail_bytes & 0x7) << 16
    command |= (data & 0xFFFFFFFF) << 32
    return command


def command_hex(command: int) -> str:
    return f"{command & 0xFFFFFFFFFFFFFFFF:016x}"


def iter_payload_words(payload: Sequence[int], data_bytes: int = 4
                       ) -> Iterable[tuple[int, int, bool]]:
    """Yield ``(word, valid_bytes, is_final)`` for a payload."""
    if not payload:
        return
    offset = 0
    while offset < len(payload):
        word, count = pack_lane_word(payload, offset, data_bytes)
        offset += count
        yield word, count, offset >= len(payload)
