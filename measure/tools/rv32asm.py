"""Minimal RV32IM assembler used to build the measurement firmware.

The assembler only implements the small instruction subset the firmware
needs, which keeps the project self-contained (no external RISC-V toolchain
is available in this environment).  It performs two passes so that labels
may be used before they are defined.
"""

from __future__ import annotations

from dataclasses import dataclass, field

REG = {f"x{i}": i for i in range(32)}
for _i, _name in enumerate(
    [
        "zero", "ra", "sp", "gp", "tp", "t0", "t1", "t2",
        "s0", "s1", "a0", "a1", "a2", "a3", "a4", "a5",
        "a6", "a7", "s2", "s3", "s4", "s5", "s6", "s7",
        "s8", "s9", "s10", "s11", "t3", "t4", "t5", "t6",
    ]
):
    REG[_name] = _i
REG["fp"] = REG["s0"]


class AsmError(Exception):
    pass


def _reg(token: str) -> int:
    token = token.strip().lower()
    if token not in REG:
        raise AsmError(f"unknown register: {token}")
    return REG[token]


def _imm(token: str, symbols: dict[str, int], pc: int) -> int:
    token = token.strip()
    try:
        if token.startswith("%hi(") and token.endswith(")"):
            target = _imm(token[4:-1], symbols, pc)
            return (target + 0x800) >> 12
        if token.startswith("%lo(") and token.endswith(")"):
            target = _imm(token[4:-1], symbols, pc)
            return target & 0xFFF
        if token in symbols:
            return symbols[token]
        if token.lower().startswith("0x"):
            return int(token, 16)
        if token.lower().startswith("-0x"):
            return -int(token[1:], 16)
        return int(token, 10)
    except ValueError as exc:
        raise AsmError(f"bad immediate or undefined symbol: {token}") from exc


def _lookup(token: str, program: Program) -> int:
    token = token.strip()
    if token in program.labels:
        return program.labels[token]
    if token in program.rodata_labels:
        return program.rodata_labels[token]
    return _imm(token, program.labels, 0)


def _mask(value: int, bits: int) -> int:
    return value & ((1 << bits) - 1)


def _r(funct7: int, rs2: int, rs1: int, funct3: int, rd: int, opcode: int) -> int:
    return (
        (funct7 << 25) | (rs2 << 20) | (rs1 << 15)
        | (funct3 << 12) | (rd << 7) | opcode
    )


def _i(imm: int, rs1: int, funct3: int, rd: int, opcode: int) -> int:
    return (_mask(imm, 12) << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def _s(imm: int, rs2: int, rs1: int, funct3: int, opcode: int) -> int:
    imm = _mask(imm, 12)
    return (
        ((imm >> 5) << 25) | (rs2 << 20) | (rs1 << 15)
        | (funct3 << 12) | ((imm & 0x1F) << 7) | opcode
    )


def _b(imm: int, rs2: int, rs1: int, funct3: int, opcode: int) -> int:
    imm = _mask(imm, 13)
    return (
        (((imm >> 12) & 1) << 31) | (((imm >> 5) & 0x3F) << 25)
        | (rs2 << 20) | (rs1 << 15) | (funct3 << 12)
        | (((imm >> 1) & 0xF) << 8) | (((imm >> 11) & 1) << 7) | opcode
    )


def _u(imm: int, rd: int, opcode: int) -> int:
    return ((_mask(imm, 20) << 12) & 0xFFFFF000) | (rd << 7) | opcode


def _j(imm: int, rd: int, opcode: int) -> int:
    imm = _mask(imm, 21)
    return (
        (((imm >> 20) & 1) << 31) | (((imm >> 1) & 0x3FF) << 21)
        | (((imm >> 11) & 1) << 20) | (((imm >> 12) & 0xFF) << 12)
        | (rd << 7) | opcode
    )


@dataclass
class Program:
    base: int
    words: list[int] = field(default_factory=list)
    labels: dict[str, int] = field(default_factory=dict)
    source: list[tuple[int, str]] = field(default_factory=list)
    globals: set[str] = field(default_factory=set)
    # (name, address, size_in_bytes, bind, type)
    func_symbols: list[tuple[str, int, int, int]] = field(default_factory=list)
    rodata: bytearray = field(default_factory=bytearray)
    rodata_labels: dict[str, int] = field(default_factory=dict)

    @property
    def size(self) -> int:
        return len(self.words) * 4


def _is_label_token(token: str) -> bool:
    head = token.split(":", 1)[0].strip()
    return bool(head) and all(c.isalnum() or c in "._" for c in head)


def assemble(lines: list[str], base: int, rodata_base: int | None = None) -> Program:
    """Assemble RV32IM source into a word list located at ``base``."""
    program = Program(base=base)
    statements: list[tuple[str, list[str], int, str]] = []
    current_section = ".text"

    # First pass: collect labels and statement positions.
    for raw in lines:
        line = raw.split("#", 1)[0].split(";", 1)[0].strip()
        if not line:
            continue
        if ":" in line and _is_label_token(line):
            name, rest = line.split(":", 1)
            name = name.strip()
            if current_section == ".rodata":
                if name in program.rodata_labels:
                    raise AsmError(f"duplicate label: {name}")
                program.rodata_labels[name] = (rodata_base or 0) + len(program.rodata)
            else:
                if name in program.labels:
                    raise AsmError(f"duplicate label: {name}")
                program.labels[name] = base + len(program.words) * 4
            line = rest.strip()
            if not line:
                continue
        if line.startswith("."):
            directive = line.split(None, 1)[0].lower()
            if directive == ".section":
                current_section = line.split(None, 1)[1].strip()
                continue
            if directive in (".text", ".data"):
                current_section = directive
                continue
            if directive == ".asciz" and current_section == ".rodata":
                payload = _parse_c_string(line.split(None, 1)[1]) + b"\x00"
                program.rodata += payload
                continue
            if directive in (".globl", ".global"):
                for sym in line.split(None, 1)[1].split(","):
                    program.globals.add(sym.strip())
                continue
            if directive == ".word":
                for token in line.split(None, 1)[1].split(","):
                    statements.append((".word", [token.strip()], len(program.words), raw.strip()))
                    program.words.append(0)
                continue
            if directive in (".align",
                             ".p2align", ".balign", ".type", ".size"):
                # Alignment for a word-addressed ISA with 4-byte words is a no-op.
                continue
            raise AsmError(f"unsupported directive: {line}")
        if current_section == ".rodata":
            raise AsmError(f"unexpected instruction in .rodata: {line}")
        mnemonic, *operands = [p.strip() for p in line.split(None, 1)]
        args = [a.strip() for a in operands[0].split(",")] if operands else []
        mnemonic = mnemonic.lower()
        if mnemonic == "li":
            # Expand to lui+addi so full 32-bit constants (e.g. MMIO bases) work.
            statements.append(("lui", [args[0], "%hi(" + args[1] + ")"],
                               len(program.words), raw.strip()))
            program.words.append(0)
            statements.append(("addi", [args[0], args[0], "%lo(" + args[1] + ")"],
                               len(program.words), raw.strip()))
            program.words.append(0)
        else:
            statements.append((mnemonic, args, len(program.words), raw.strip()))
            program.words.append(0)

    # Second pass: encode.  Merge rodata labels so every resolver sees one map.
    all_symbols = dict(program.labels)
    all_symbols.update(program.rodata_labels)
    for mnemonic, args, index, raw in statements:
        pc = base + index * 4
        if mnemonic == ".word":
            program.words[index] = _mask(_imm(args[0], all_symbols, pc), 32)
        else:
            program.words[index] = _encode(mnemonic, args, all_symbols, pc, raw)
        program.source.append((pc, raw))
    _build_func_symbols(program)
    return program


def _parse_c_string(token: str) -> bytes:
    token = token.strip()
    if len(token) < 2 or token[0] != '"' or token[-1] != '"':
        raise AsmError(f"bad string literal: {token}")
    body = token[1:-1]
    out = bytearray()
    escapes = {"n": 0x0A, "t": 0x09, "r": 0x0D, "0": 0x00,
               "\\": 0x5C, '"': 0x22}
    index = 0
    while index < len(body):
        ch = body[index]
        if ch == "\\" and index + 1 < len(body):
            nxt = body[index + 1]
            if nxt not in escapes:
                raise AsmError(f"unsupported escape: \\{nxt}")
            out.append(escapes[nxt])
            index += 2
            continue
        out.extend(ch.encode())
        index += 1
    return bytes(out)


def _build_func_symbols(program: Program) -> None:
    """Derive STT_FUNC symbols from labelled, declared-global code labels."""
    ordered = sorted(program.labels.items(), key=lambda kv: kv[1])
    for position, (name, addr) in enumerate(ordered):
        if name not in program.globals:
            continue
        next_addr = ordered[position + 1][1] if position + 1 < len(ordered) else program.base + program.size
        size = max(0, next_addr - addr)
        program.func_symbols.append((name, addr, size, 2))  # STT_FUNC


def _encode(mnemonic: str, args: list[str], symbols: dict[str, int], pc: int, raw: str) -> int:
    def imm(token: str) -> int:
        return _imm(token, symbols, pc)

    try:
        if mnemonic == "j":
            return _j(imm(args[0]) - pc, _reg("zero"), 0x6F)
        if mnemonic == "mv":
            return _i(0, _reg(args[1]), 0, _reg(args[0]), 0x13)
        if mnemonic == "not":
            return _i(-1, _reg(args[1]), 7, _reg(args[0]), 0x13)
        if mnemonic == "neg":
            return _r(0x20, _reg(args[1]), _reg("zero"), 0, _reg(args[0]), 0x33)
        if mnemonic == "ret":
            return _i(0, _reg("ra"), 0, _reg("zero"), 0x67)
        if mnemonic == "call":
            return _j(imm(args[0]) - pc, _reg("ra"), 0x6F)
        if mnemonic == "nop":
            return _i(0, 0, 0, 0, 0x13)
        if mnemonic == "lui":
            return _u(imm(args[1]), _reg(args[0]), 0x37)
        if mnemonic == "addi":
            return _i(imm(args[2]), _reg(args[1]), 0, _reg(args[0]), 0x13)
        if mnemonic == "slti":
            return _i(imm(args[2]), _reg(args[1]), 2, _reg(args[0]), 0x13)
        if mnemonic == "xori":
            return _i(imm(args[2]), _reg(args[1]), 4, _reg(args[0]), 0x13)
        if mnemonic == "ori":
            return _i(imm(args[2]), _reg(args[1]), 6, _reg(args[0]), 0x13)
        if mnemonic == "andi":
            return _i(imm(args[2]), _reg(args[1]), 7, _reg(args[0]), 0x13)
        if mnemonic == "add":
            return _r(0x00, _reg(args[2]), _reg(args[1]), 0, _reg(args[0]), 0x33)
        if mnemonic == "sub":
            return _r(0x20, _reg(args[2]), _reg(args[1]), 0, _reg(args[0]), 0x33)
        if mnemonic == "sll":
            return _r(0x00, _reg(args[2]), _reg(args[1]), 1, _reg(args[0]), 0x33)
        if mnemonic == "slt":
            return _r(0x00, _reg(args[2]), _reg(args[1]), 2, _reg(args[0]), 0x33)
        if mnemonic == "xor":
            return _r(0x00, _reg(args[2]), _reg(args[1]), 4, _reg(args[0]), 0x33)
        if mnemonic == "srl":
            return _r(0x00, _reg(args[2]), _reg(args[1]), 5, _reg(args[0]), 0x33)
        if mnemonic == "sra":
            return _r(0x20, _reg(args[2]), _reg(args[1]), 5, _reg(args[0]), 0x33)
        if mnemonic == "or":
            return _r(0x00, _reg(args[2]), _reg(args[1]), 6, _reg(args[0]), 0x33)
        if mnemonic == "and":
            return _r(0x00, _reg(args[2]), _reg(args[1]), 7, _reg(args[0]), 0x33)
        if mnemonic == "mul":
            return _r(0x01, _reg(args[2]), _reg(args[1]), 0, _reg(args[0]), 0x33)
        if mnemonic == "lw":
            base, off = _split_mem(args[1])
            return _i(imm(off), _reg(base), 2, _reg(args[0]), 0x03)
        if mnemonic == "lh":
            base, off = _split_mem(args[1])
            return _i(imm(off), _reg(base), 1, _reg(args[0]), 0x03)
        if mnemonic == "lbu":
            base, off = _split_mem(args[1])
            return _i(imm(off), _reg(base), 4, _reg(args[0]), 0x03)
        if mnemonic == "sw":
            base, off = _split_mem(args[1])
            return _s(imm(off), _reg(args[0]), _reg(base), 2, 0x23)
        if mnemonic == "sh":
            base, off = _split_mem(args[1])
            return _s(imm(off), _reg(args[0]), _reg(base), 1, 0x23)
        if mnemonic == "sb":
            base, off = _split_mem(args[1])
            return _s(imm(off), _reg(args[0]), _reg(base), 0, 0x23)
        if mnemonic in ("beq", "bne", "blt", "bge", "bltu", "bgeu"):
            f3 = {"beq": 0, "bne": 1, "blt": 4, "bge": 5, "bltu": 6, "bgeu": 7}[mnemonic]
            target = imm(args[2])
            return _b(target - pc, _reg(args[1]), _reg(args[0]), f3, 0x63)
        if mnemonic in ("jalr",):
            base, off = _split_mem(args[1])
            return _i(imm(off), _reg(base), 0, _reg(args[0]), 0x67)
        if mnemonic == "jal":
            target = imm(args[1])
            return _j(target - pc, _reg(args[0]), 0x6F)
        if mnemonic == "csrrw":
            return _i(imm(args[1]), _reg(args[2]), 1, _reg(args[0]), 0x73)
        if mnemonic == "csrw":
            return _i(imm(args[0]), _reg(args[1]), 1, _reg("zero"), 0x73)
        if mnemonic == "csrr":
            return _i(imm(args[1]), _reg("zero"), 2, _reg(args[0]), 0x73)
        if mnemonic == "csrrs":
            return _i(imm(args[1]), _reg(args[2]), 2, _reg(args[0]), 0x73)
        if mnemonic == "csrrc":
            return _i(imm(args[1]), _reg(args[2]), 3, _reg(args[0]), 0x73)
        if mnemonic == "csrrwi":
            return _i(imm(args[1]), int(args[2], 10), 5, _reg(args[0]), 0x73)
        if mnemonic == "mret":
            return 0x30200073
        if mnemonic == "ecall":
            return 0x00000073
        if mnemonic == "ebreak":
            return 0x00100073
        if mnemonic == "wfi":
            return 0x10500073
        if mnemonic == "fence":
            return 0x0FF0000F
    except AsmError:
        raise
    except Exception as exc:  # pragma: no cover - defensive
        raise AsmError(f"failed to encode {raw!r}: {exc}") from exc
    raise AsmError(f"unsupported mnemonic: {mnemonic} ({raw})")


def _split_mem(operand: str) -> tuple[str, str]:
    """Split ``offset(reg)`` into ``(reg, offset)``."""
    if "(" not in operand:
        raise AsmError(f"expected offset(reg), got: {operand}")
    offset, rest = operand.split("(", 1)
    reg = rest.rstrip(")")
    return reg.strip(), (offset.strip() or "0")


def to_bytes(program: Program) -> bytes:
    out = bytearray()
    for word in program.words:
        out += word.to_bytes(4, "little", signed=False)
    return bytes(out)
