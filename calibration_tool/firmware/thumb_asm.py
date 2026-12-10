"""Minimal Thumb (ARMv7-M) assembler used to build the calibration firmware.

The sandbox blocks the system C toolchain, so the firmware is assembled with
this tiny, dependency-free encoder. It supports only the small, fixed
instruction subset the firmware needs and emits little-endian halfwords.

Labels are written as ``name:``. A literal pool is emitted explicitly with
``.ltorg``; ``ldr Rt, =value`` reserves a word in the active pool and resolves
to a PC-relative ``ldr``. Branch targets and pool offsets are fixed up when the
program is linked, so forward references are allowed.
"""

REG_NAMES = {f"r{i}": i for i in range(8)}
REG_NAMES.update({f"R{i}": i for i in range(8)})


class AssemblyError(Exception):
    pass


def _reg(token):
    if isinstance(token, int):
        if not 0 <= token < 8:
            raise AssemblyError(f"register r{token} out of low-register range")
        return token
    token = token.strip()
    if token not in REG_NAMES:
        raise AssemblyError(f"expected low register r0-r7, got {token!r}")
    return REG_NAMES[token]


def _imm(token, width):
    if isinstance(token, int):
        value = token
    else:
        value = int(token.strip().lstrip("#"), 0)
    if not 0 <= value < (1 << width):
        raise AssemblyError(f"immediate {value} does not fit in {width} bits")
    return value


def _align4(offset):
    return (offset + 3) & ~3


class Program:
    """Accumulates halfwords and resolves labels / literal pools."""

    def __init__(self):
        # Each entry is either an int halfword or a ("pool",) marker.
        self._words = []
        self.labels = {}
        self._pool = []          # list of (word_index, value)
        self._fixups = []        # (word_index, label, kind)

    @property
    def size(self):
        return len(self._words) * 2

    def label(self, name):
        if name in self.labels:
            raise AssemblyError(f"duplicate label {name!r}")
        self.labels[name] = len(self._words) * 2

    def emit(self, halfword):
        self._words.append(halfword & 0xFFFF)

    # -- instruction helpers -------------------------------------------------

    def movs(self, rd, imm8):
        self.emit(0x2000 | (_reg(rd) << 8) | _imm(imm8, 8))

    def mov(self, rd, rm):
        self.emit(0x4600 | (_reg(rm) << 3) | _reg(rd))

    def adds_imm(self, rd, imm8):
        self.emit(0x3000 | (_reg(rd) << 8) | _imm(imm8, 8))

    def add_reg(self, rd, rn, rm):
        # adds Rd, Rn, Rm (low registers)
        self.emit(0x1800 | (_reg(rm) << 6) | (_reg(rn) << 3) | _reg(rd))

    def sub_imm(self, rd, imm8):
        # subs Rd, #imm8
        self.emit(0x3800 | (_reg(rd) << 8) | _imm(imm8, 8))

    def sub_reg(self, rd, rn, rm):
        # subs Rd, Rn, Rm (low registers)
        self.emit(0x1A00 | (_reg(rm) << 6) | (_reg(rn) << 3) | _reg(rd))

    def ldr_literal(self, rt, value):
        # Reserve a pool word; the PC-relative offset is fixed up at link.
        instr_index = len(self._words)
        self.emit(0x4800 | (_reg(rt) << 8))
        self._pool.append((instr_index, value))

    def ldr_indirect(self, rt, rn, imm5=0):
        self.emit(0x6800 | (_imm(imm5, 5) << 6) | (_reg(rn) << 3) | _reg(rt))

    def str_indirect(self, rt, rn, imm5=0):
        self.emit(0x6000 | (_imm(imm5, 5) << 6) | (_reg(rn) << 3) | _reg(rt))

    def ldrb(self, rt, rn, imm5=0):
        self.emit(0x7800 | (_imm(imm5, 5) << 6) | (_reg(rn) << 3) | _reg(rt))

    def strb(self, rt, rn, imm5=0):
        self.emit(0x7000 | (_imm(imm5, 5) << 6) | (_reg(rn) << 3) | _reg(rt))

    def lsl(self, rd, rm, shift5):
        self.emit(0x0000 | (_imm(shift5, 5) << 6)
                  | (_reg(rm) << 3) | _reg(rd))

    def lsr(self, rd, rm, shift5):
        self.emit(0x0800 | (_imm(shift5, 5) << 6)
                  | (_reg(rm) << 3) | _reg(rd))

    def and_(self, rd, rm):
        self.emit(0x4000 | (_reg(rm) << 3) | _reg(rd))

    def orr(self, rd, rm):
        self.emit(0x4300 | (_reg(rm) << 3) | _reg(rd))

    def eor(self, rd, rm):
        self.emit(0x4040 | (_reg(rm) << 3) | _reg(rd))

    def cmp(self, rn, rm):
        self.emit(0x4280 | (_reg(rm) << 3) | _reg(rn))

    def branch(self, label):
        instr_index = len(self._words)
        self.emit(0xE000)
        self._fixups.append((instr_index, label, "b"))

    def bl(self, label):
        # bl / blx label: a 32-bit Thumb-2 v6 branch-with-link pair.
        hi_index = len(self._words)
        self.emit(0xF000)
        self.emit(0xF800)
        self._fixups.append((hi_index, label, "bl"))

    def beq(self, label):
        instr_index = len(self._words)
        self.emit(0xD000)
        self._fixups.append((instr_index, label, "b_cond"))

    def bne(self, label):
        instr_index = len(self._words)
        self.emit(0xD100)
        self._fixups.append((instr_index, label, "b_cond"))

    def bcc(self, label):
        # branch if carry clear (unsigned lower, C=0)
        instr_index = len(self._words)
        self.emit(0xD300)
        self._fixups.append((instr_index, label, "b_cond"))

    def blx(self, rm):
        # blx Rm (low register); allows calling into another Thumb routine.
        self.emit(0x4780 | (_reg(rm) << 3))

    def bx(self, rm):
        self.emit(0x4700 | (_reg(rm) << 3))

    def push(self, regs, lr=False):
        mask = 0
        for reg in regs:
            if reg in ("lr", "pc"):
                continue
            mask |= 1 << _reg(reg)
        self.emit(0xB400 | (0x100 if lr else 0) | (mask & 0xFF))

    def pop(self, regs, pc=False):
        mask = 0
        for reg in regs:
            if reg in ("lr", "pc"):
                continue
            mask |= 1 << _reg(reg)
        self.emit(0xBC00 | (0x100 if pc else 0) | (mask & 0xFF))

    def mov_sp_from(self, rm):
        # mov sp, Rm (high-register move, SYSm=0)
        self.emit(0x4685 | (_reg(rm) << 3) & 0xFFFF)

    def mov_from_sp(self, rd):
        # mov Rd, sp
        self.emit(0x4668 | _reg(rd))

    def bkpt(self, imm8=0xAB):
        self.emit(0xBE00 | _imm(imm8, 8))

    def nop(self):
        self.emit(0xBF00)

    # -- assembly / linking --------------------------------------------------

    def assemble(self, source):
        for raw_line in source.splitlines():
            line = raw_line.split(";", 1)[0].strip()
            if not line:
                continue
            if line.endswith(":"):
                self.label(line[:-1].strip())
                continue
            mnemonic, _, operands = line.partition(" ")
            args = [a.strip() for a in operands.split(",")] if operands else []
            self._dispatch(mnemonic.lower(), args)
        return self

    def _dispatch(self, mnemonic, args):
        if mnemonic == "movs":
            self.movs(args[0], args[1])
        elif mnemonic == "mov":
            self.mov(args[0], args[1])
        elif mnemonic == "adds":
            self.adds_imm(args[0], args[1])
        elif mnemonic == "add":
            self.add_reg(args[0], args[1], args[2])
        elif mnemonic == "subs":
            self.sub_imm(args[0], args[1])
        elif mnemonic == "sub":
            self.sub_reg(args[0], args[1], args[2])
        elif mnemonic == "ldr" and len(args) == 2 and args[1].startswith("="):
            self.ldr_literal(args[0], int(args[1][1:], 0))
        elif mnemonic == "ldr":
            self.ldr_indirect(args[0], args[1],
                              int(args[2], 0) if len(args) > 2 else 0)
        elif mnemonic == "str":
            self.str_indirect(args[0], args[1],
                              int(args[2], 0) if len(args) > 2 else 0)
        elif mnemonic == "ldrb":
            self.ldrb(args[0], args[1],
                      int(args[2], 0) if len(args) > 2 else 0)
        elif mnemonic == "strb":
            self.strb(args[0], args[1],
                      int(args[2], 0) if len(args) > 2 else 0)
        elif mnemonic == "lsls":
            self.lsl(args[0], args[1], args[2])
        elif mnemonic == "lsrs":
            self.lsr(args[0], args[1], args[2])
        elif mnemonic == "ands":
            self.and_(args[0], args[1])
        elif mnemonic == "orrs":
            self.orr(args[0], args[1])
        elif mnemonic == "eors":
            self.eor(args[0], args[1])
        elif mnemonic == "cmp":
            self.cmp(args[0], args[1])
        elif mnemonic == "b":
            self.branch(args[0])
        elif mnemonic == "bl":
            self.bl(args[0])
        elif mnemonic == "beq":
            self.beq(args[0])
        elif mnemonic == "bne":
            self.bne(args[0])
        elif mnemonic == "bcc":
            self.bcc(args[0])
        elif mnemonic == "blx":
            self.blx(args[0])
        elif mnemonic == "bx":
            self.bx(args[0])
        elif mnemonic == "push":
            self.push([a for a in args if a != "lr"], lr="lr" in args)
        elif mnemonic == "pop":
            self.pop([a for a in args if a != "pc"], pc="pc" in args)
        elif mnemonic == "msr" and args[0].lower() == "sp":
            self.mov_sp_from(args[1])
        elif mnemonic == "mrs" and args[1].lower() == "sp":
            self.mov_from_sp(args[0])
        elif mnemonic == "bkpt":
            self.bkpt(int(args[0], 0) if args else 0xAB)
        elif mnemonic == "nop":
            self.nop()
        else:
            raise AssemblyError(f"unsupported mnemonic {mnemonic!r}")

    def link(self):
        """Resolve literal pools and branches, returning raw little-endian."""
        words = list(self._words)

        # Group consecutive pool reservations into aligned literal pools.
        # Each pool is placed immediately after the instruction that needs it
        # would overrun; simplest correct strategy: place one shared pool at
        # the end, since the whole firmware stays well within the 1 KiB ldr
        # literal range.
        if self._pool:
            while len(words) % 2:
                words.append(0xBF00)  # nop padding to halfword-pair boundary
            pool_start = len(words) * 2
            pool_slots = {}
            for instr_index, value in self._pool:
                if value not in pool_slots:
                    pool_slots[value] = pool_start + len(pool_slots) * 4
                target = pool_slots[value]
                pc = (instr_index * 2 + 4) & ~3
                offset = target - pc
                if not 0 <= offset < (1 << 10):
                    raise AssemblyError("literal pool out of ldr range")
                slot = offset >> 2
                rt_field = words[instr_index] & 0x0700
                words[instr_index] = 0x4800 | rt_field | (slot & 0xFF)
            for value, _addr in sorted(pool_slots.items(),
                                       key=lambda item: item[1]):
                words.append(value & 0xFFFF)
                words.append((value >> 16) & 0xFFFF)

        for instr_index, label, kind in self._fixups:
            target = self.labels[label]
            if kind == "bl":
                pc = instr_index * 2 + 4
                delta = target - pc
                if not -(1 << 25) <= delta < (1 << 25):
                    raise AssemblyError("bl out of range")
                s = (delta >> 24) & 1
                i1 = (~(delta >> 23)) & 1
                i2 = (~(delta >> 22)) & 1
                imm10 = (delta >> 12) & 0x3FF
                imm11 = (delta >> 1) & 0x7FF
                words[instr_index] = 0xF000 | (s << 10) | imm10
                words[instr_index + 1] = (
                    0xF800 | (i1 << 13) | (i2 << 11) | imm11
                )
                continue
            pc = instr_index * 2 + 4
            delta = target - pc
            if kind == "b":
                if not -(1 << 11) <= delta < (1 << 11):
                    raise AssemblyError("branch out of range")
                words[instr_index] = 0xE000 | ((delta >> 1) & 0x7FF)
            else:
                if not -(1 << 8) <= delta < (1 << 8):
                    raise AssemblyError("conditional branch out of range")
                base = words[instr_index] & 0xFF00
                words[instr_index] = base | ((delta >> 1) & 0xFF)

        return b"".join(halfword.to_bytes(2, "little") for halfword in words)
