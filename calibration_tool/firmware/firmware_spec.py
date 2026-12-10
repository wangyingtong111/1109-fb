"""Bare-metal firmware that performs the bounded calibration observation.

The image runs on an emulated Stellaris LM3S (Cortex-M3). On reset it:

1. fetches the single-character board id from the semihosting command line,
2. resolves the board through an ELF-resident board table (never a marker scan),
3. copies exactly one 16-byte window out of the calibration section, and
4. emits a fixed ASCII observation frame on the UART, then calls SYS_EXIT.

An unknown board id produces a ``BAD_BOARD`` status frame instead of a value.
Only r0-r7 are used, which matches the small Thumb encoder in thumb_asm.py.

Observation frame (all lines terminated by LF)::

    CALFRAME v1
    BOARD=<A|B>
    OFFSET=<hex32 record offset actually accessed>
    WINDOW=<32 hex chars, the 16 raw bytes observed>
    ENDIAN=<hex32 endian mode word from the selected board slot>
    HALF=<hex32 control-half select word from the selected board slot>
    STATUS=OK
"""

from .elf_emitter import Section, emit_elf
from .thumb_asm import Program

STACK_TOP = 0x20008000
RESET_HANDLER = 0x00000009        # flash address 8 plus the Thumb bit

UART0_DR = 0x4000C000             # Stellaris UART0 data register
SEMI_GET_CMDLINE = 0x15
SEMI_EXIT = 0x18
ADP_STOPPED_APPLICATION_EXIT = 0x20026

STRINGS = {
    # Every string is NUL terminated because emit_cstring scans for a NUL.
    "header": b"CALFRAME v1\n\x00",
    "board_prefix": b"BOARD=\x00",
    "offset_prefix": b"OFFSET=\x00",
    "window_prefix": b"WINDOW=\x00",
    "endian_prefix": b"ENDIAN=\x00",
    "half_prefix": b"HALF=\x00",
    "status_ok": b"STATUS=OK\n\x00",
    "status_bad": b"STATUS=BAD_BOARD\n\x00",
    "newline": b"\n\x00",
}

WINDOW_SIZE = 16
BOARD_SLOT_SIZE = 12             # record offset, endian mode, half select


def build_code(sym):
    """Assemble reset plus subroutines; code starts at flash byte 8."""
    p = Program()

    # ------------------------------------------------------------------ reset
    p.label("reset")
    p.ldr_literal(0, sym["stack_top"])
    p.assemble("msr sp, r0")

    # SYS_GET_CMDLINE block: {buffer ptr, capacity -> returned length}.
    p.ldr_literal(0, sym["cmdline_buf"])
    p.ldr_literal(1, sym["cmdline_block"])
    p.movs(0, SEMI_GET_CMDLINE)
    p.bkpt(0xAB)
    p.ldr_literal(1, sym["cmdline_len"])
    p.ldr_indirect(1, 1)
    p.movs(2, 1)
    p.cmp(1, 2)
    p.bne("bad_board")

    p.ldr_literal(0, sym["cmdline_buf"])
    p.ldrb(0, 0)
    p.movs(1, ord("A"))
    p.cmp(0, 1)
    p.beq("select_a")
    p.movs(1, ord("B"))
    p.cmp(0, 1)
    p.bne("bad_board")

    p.ldr_literal(4, sym["board_table"])
    p.adds_imm(4, BOARD_SLOT_SIZE)            # board B slot
    p.branch("got_board")
    p.label("select_a")
    p.ldr_literal(4, sym["board_table"])
    p.label("got_board")                       # r4 = selected table slot

    # ----------------------------- bounded read: exactly WINDOW_SIZE bytes
    p.ldr_indirect(5, 4, 0)                   # record offset
    p.ldr_literal(6, sym["calib_base"])
    p.add_reg(5, 6, 5)                        # r5 = absolute source window
    p.ldr_literal(3, sym["window_buf"])
    p.movs(7, 0)
    p.label("read_loop")
    p.movs(0, WINDOW_SIZE)
    p.cmp(7, 0)
    p.beq("read_done")
    p.ldrb(0, 5)
    p.strb(0, 3)
    p.adds_imm(5, 1)
    p.adds_imm(3, 1)
    p.adds_imm(7, 1)
    p.branch("read_loop")
    p.label("read_done")

    # ------------------------------------------------------------ frame emit
    p.ldr_literal(0, sym["str_header"])
    p.bl("emit_cstring")

    p.ldr_literal(0, sym["str_board_prefix"])
    p.bl("emit_cstring")
    p.ldr_literal(0, sym["cmdline_buf"])
    p.ldrb(0, 0)
    p.bl("emit_raw_byte")
    p.ldr_literal(0, sym["str_newline"])
    p.bl("emit_cstring")

    p.ldr_literal(0, sym["str_offset_prefix"])
    p.bl("emit_cstring")
    p.ldr_indirect(0, 4, 0)
    p.bl("emit_hex32")
    p.ldr_literal(0, sym["str_newline"])
    p.bl("emit_cstring")

    p.ldr_literal(0, sym["str_window_prefix"])
    p.bl("emit_cstring")
    p.ldr_literal(6, sym["window_buf"])
    p.movs(7, 0)
    p.label("emit_window")
    p.movs(0, WINDOW_SIZE)
    p.cmp(7, 0)
    p.beq("window_done")
    p.ldrb(0, 6)
    p.bl("emit_hex_byte")
    p.adds_imm(6, 1)
    p.adds_imm(7, 1)
    p.branch("emit_window")
    p.label("window_done")
    p.ldr_literal(0, sym["str_newline"])
    p.bl("emit_cstring")

    p.ldr_literal(0, sym["str_endian_prefix"])
    p.bl("emit_cstring")
    p.ldr_indirect(0, 4, 1)
    p.bl("emit_hex32")
    p.ldr_literal(0, sym["str_newline"])
    p.bl("emit_cstring")

    p.ldr_literal(0, sym["str_half_prefix"])
    p.bl("emit_cstring")
    p.ldr_indirect(0, 4, 2)
    p.bl("emit_hex32")
    p.ldr_literal(0, sym["str_newline"])
    p.bl("emit_cstring")

    p.ldr_literal(0, sym["str_status_ok"])
    p.bl("emit_cstring")
    p.branch("finish")

    p.label("bad_board")
    p.ldr_literal(0, sym["str_header"])
    p.bl("emit_cstring")
    p.ldr_literal(0, sym["str_status_bad"])
    p.bl("emit_cstring")

    p.label("finish")
    p.ldr_literal(1, sym["exit_block"])
    p.movs(0, SEMI_EXIT)
    p.bkpt(0xAB)
    p.label("hang")
    p.branch("hang")

    # ------------------------------------------------------------- emit helpers
    p.label("emit_cstring")
    p.push(["r3", "lr"], lr=True)
    p.mov(3, 0)
    p.label("cstring_loop")
    p.ldrb(0, 3)
    p.movs(1, 0)
    p.cmp(0, 1)
    p.beq("cstring_done")
    p.bl("emit_raw_byte")
    p.adds_imm(3, 1)
    p.branch("cstring_loop")
    p.label("cstring_done")
    p.pop(["r3"], pc=True)

    # Write the single byte in r0 verbatim to the UART.
    p.label("emit_raw_byte")
    p.push(["r1", "lr"], lr=True)
    p.ldr_literal(1, sym["uart_dr"])
    p.ldr_indirect(1, 1)
    p.str_indirect(0, 1)
    p.pop(["r1"], pc=True)

    # Write r0 as two uppercase hex characters.
    p.label("emit_hex_byte")
    p.push(["r3", "lr"], lr=True)
    p.mov(3, 0)                                # preserve input in r3
    p.assemble("lsrs r0, r0, 4")
    p.bl("emit_nibble")
    p.mov(0, 3)
    p.movs(1, 0x0F)
    p.and_(0, 1)
    p.bl("emit_nibble")
    p.pop(["r3"], pc=True)

    p.label("emit_nibble")
    p.push(["r1", "lr"], lr=True)
    p.movs(1, 10)
    p.cmp(0, 1)
    p.bcc("nibble_digit")
    p.sub_imm(0, 10)
    p.adds_imm(0, ord("A"))
    p.branch("nibble_write")
    p.label("nibble_digit")
    p.adds_imm(0, ord("0"))
    p.label("nibble_write")
    p.ldr_literal(1, sym["uart_dr"])
    p.ldr_indirect(1, 1)
    p.str_indirect(0, 1)
    p.pop(["r1"], pc=True)

    # Write r0 as eight uppercase hex characters, MSB first.
    p.label("emit_hex32")
    # Store the word in a RAM scratch slot and emit the four bytes MSB first
    # by address. Helpers only touch r0-r4, so r5/r6 survive every nested call.
    p.push(["r5", "r6", "lr"], lr=True)
    p.ldr_literal(5, sym["hex_scratch"])
    p.str_indirect(0, 5)                    # save input word
    p.movs(6, 0)                           # byte index 0..3
    p.label("hex32_loop")
    # Emit MSB first: byte address = scratch + 3 - index.
    p.movs(0, 3)
    p.sub_reg(0, 0, 6)
    p.add_reg(0, 5, 0)
    p.ldrb(0, 0)
    p.bl("emit_hex_byte")
    p.adds_imm(6, 1)
    p.movs(0, 4)
    p.cmp(6, 0)
    p.bne("hex32_loop")
    p.pop(["r5", "r6"], pc=True)

    return p


def build_image(calib_blob, board_rows, out_path):
    """Package code, calibration data and runtime data into a loadable ELF."""
    import struct

    def u32(value):
        return struct.pack("<I", value & 0xFFFFFFFF)

    vectors = u32(STACK_TOP) + u32(RESET_HANDLER)
    code_origin = len(vectors)

    provisional = {
        "stack_top": STACK_TOP,
        "cmdline_block": 0x20000000,
        "cmdline_buf": 0x20000100,
        "cmdline_len": 0x20000004,
        "board_table": 0x00001000,
        "calib_base": 0x00000800,
        "window_buf": 0x20000200,
        "exit_block": 0x20000300,
        "hex_scratch": 0x20000308,
        "uart_dr": 0x00000C00,
        **{f"str_{name}": 0x00000500 + i * 32
           for i, name in enumerate(STRINGS)},
    }
    code_size = len(build_code(provisional).link())
    rodata_origin = (code_origin + code_size + 3) & ~3
    cursor = rodata_origin

    string_addrs = {}
    for name, blob in STRINGS.items():
        string_addrs[name] = cursor
        cursor += len(blob)

    cursor = (cursor + 3) & ~3               # align calibration section
    calib_addr = cursor
    cursor += len(calib_blob)

    cursor = (cursor + 3) & ~3               # align board table for ldr
    board_table_addr = cursor
    board_table = b"".join(u32(word) for row in board_rows for word in row)
    cursor += len(board_table)

    cursor = (cursor + 3) & ~3
    uart_addr = cursor
    uart_data = u32(UART0_DR)
    cursor += 4

    ram = 0x20000000
    cmdline_block_addr = ram
    cmdline_cap_addr = ram + 4
    cmdline_len_addr = ram + 4
    cmdline_buf_addr = ram + 8
    cmdline_buf_size = 64
    window_buf_addr = cmdline_buf_addr + cmdline_buf_size
    exit_block_addr = window_buf_addr + WINDOW_SIZE
    hex_scratch_addr = exit_block_addr + 8
    exit_block = u32(ADP_STOPPED_APPLICATION_EXIT) + u32(0)

    symbols = {
        "stack_top": STACK_TOP,
        "cmdline_block": cmdline_block_addr,
        "cmdline_buf": cmdline_buf_addr,
        "cmdline_len": cmdline_len_addr,
        "board_table": board_table_addr,
        "calib_base": calib_addr,
        "window_buf": window_buf_addr,
        "exit_block": exit_block_addr,
        "hex_scratch": hex_scratch_addr,
        "uart_dr": uart_addr,
        **{f"str_{name}": string_addrs[name] for name in STRINGS},
    }

    code = build_code(symbols).link()
    assert len(code) == code_size

    string_data = b"".join(STRINGS[name] for name in STRINGS)
    text = Section(".text", vectors + code, 0, flags=6)
    rodata_section = Section(".rodata", string_data, rodata_origin, flags=2)
    calib_section = Section(".calib", bytes(calib_blob), calib_addr, flags=2)
    board_section = Section(".boardtab", board_table, board_table_addr, flags=2)
    uart_section = Section(".uartref", uart_data, uart_addr, flags=2)
    ram_blob = (
        u32(cmdline_buf_addr) + u32(cmdline_buf_size)
        + b"\x00" * cmdline_buf_size
        + b"\x00" * WINDOW_SIZE + exit_block + b"\x00" * 4
    )
    ram_section = Section(".ramdata", ram_blob, ram, flags=3)

    info = emit_elf(out_path, RESET_HANDLER, [
        text, rodata_section, calib_section, board_section, uart_section,
        ram_section])
    info["symbols"] = symbols
    info["calib_addr"] = calib_addr
    info["board_table_addr"] = board_table_addr
    return info
