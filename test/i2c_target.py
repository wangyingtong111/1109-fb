#
# This file is part of LiteI2C.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

"""Behavioral I2C target and PHY stream driver for the Migen simulations.

``I2CTarget`` is a register-pointer device (as an I2C EEPROM or most sensors): the first byte of a
write sets the pointer, the next bytes are written at the pointer, reads return the bytes at the
pointer; the pointer increments after each byte. It sits on split pads (``scl_i/o/oe``,
``sda_i/o/oe``) and builds the wired-AND bus from the controller and target drivers, so it also
records the bus (``trace``) and the decoded events (``events``) for checks and timing measurements.

With ``addr10=True`` the target has a 10-bit address: it answers the reserved ``0b11110`` header
when the 2 address MSBs match, then the low address byte, and the read header (R/W = 1) only after
a matched write preamble of the same transaction. Several targets share the bus through ``peers``:
the target whose ``generator`` runs owns the bus and ticks its peers, so 7-bit and 10-bit devices
coexist on the same simulated bus.
"""

from migen import *
from migen.sim import passive

# I2C Pads -----------------------------------------------------------------------------------------

class I2CPads:
    def __init__(self):
        self.scl_i  = Signal(reset=1)
        self.scl_o  = Signal()
        self.scl_oe = Signal()
        self.sda_i  = Signal(reset=1)
        self.sda_o  = Signal()
        self.sda_oe = Signal()

# I2C Target ---------------------------------------------------------------------------------------

class I2CTarget:
    """Register-pointer I2C target on a simulated open-drain bus.

    Parameters
    ----------
    pads : I2CPads
        Controller side pads; the target drives ``scl_i``/``sda_i`` with the bus level.

    addr : int
        Target address (7-bit, or 10-bit with ``addr10``).

    addr10 : bool
        The target has a 10-bit address (``addr`` holds the 10 bits).

    mem : list of int
        Initial memory content (256 bytes by default).

    stretch : int
        Clock cycles the target holds SCL low after each ACK/NACK bit (0: no clock stretching).

    peers : list of I2CTarget
        Other targets on the same bus; this target's ``generator`` ticks them (do not run theirs).
    """
    def __init__(self, pads, addr=0x50, mem=None, stretch=0, addr10=False, peers=None):
        self.pads    = pads
        self.addr    = addr
        self.addr10  = addr10
        self.mem     = list(mem) if mem is not None else [(0xa1 + 0x11*i) & 0xff for i in range(256)]
        self.stretch = stretch
        self.peers   = list(peers) if peers is not None else []
        self.ptr     = 0
        self.events  = [] # (cycle, event).
        self.trace   = [] # (cycle, scl, sda) on each bus change.
        # Decoder state.
        self.state      = "idle"
        self.bit        = 0     # SCL rising edges seen in the current 9-bit frame.
        self.byte       = 0
        self.rw         = 0
        self.first      = False # Next written byte is the register pointer.
        self.ack        = False # Controller ACK of the last read byte.
        self.out        = 0     # Byte being read by the controller.
        self.sda_drive  = False # Target pulls SDA low.
        self.scl_hold   = 0     # Cycles the target still holds SCL low.
        self.selected10 = False # 10-bit write preamble matched: the read header is accepted.

    def event_names(self):
        return [e for _, e in self.events]

    def _tick(self, cycle, scl, sda, prev_scl, prev_sda):
        """One bus cycle of the target decoder, on the bus levels computed by the bus owner."""
        if self.scl_hold:
            self.scl_hold -= 1

        # START/STOP: SDA changes while SCL is high.
        if prev_scl and scl and prev_sda and not sda:
            self.events.append((cycle, "START"))
            self.state, self.bit, self.byte, self.sda_drive = "addr", 0, 0, False
        elif prev_scl and scl and not prev_sda and sda:
            self.events.append((cycle, "STOP"))
            self.state, self.sda_drive = "idle", False
            self.selected10 = False

        # SCL rising edge: sample SDA.
        elif not prev_scl and scl and self.state in ["addr", "addr2", "write", "read"]:
            if self.bit < 8:
                self.byte = (self.byte << 1) | sda
            elif self.state == "read":
                self.ack = (sda == 0)
                self.events.append((cycle, "RD 0x%02x %s" % (self.out, "ACK" if self.ack else "NACK")))
            self.bit += 1

        # SCL falling edge: update the target SDA driver.
        elif prev_scl and not scl and self.state in ["addr", "addr2", "write", "read"]:
            if self.bit == 8:
                if self.state == "addr":
                    self.rw = self.byte & 1
                    self.events.append((cycle, "ADDR 0x%02x %s" % (self.byte >> 1, "R" if self.rw else "W")))
                    if self.addr10:
                        # 10-bit target: the first byte must be the reserved 0b11110 header with
                        # the 2 address MSBs; a 7-bit address never selects the target.
                        if (self.byte >> 3) == 0b11110 and ((self.byte >> 1) & 0x3) == (self.addr >> 8):
                            if self.rw and not self.selected10:
                                # Read header without a matched write preamble: reject.
                                self.state = "wait"
                            else:
                                self.sda_drive = True
                        else:
                            self.selected10 = False
                            self.state = "wait"
                    elif (self.byte >> 1) == self.addr:
                        self.sda_drive = True
                        self.first     = True
                    else:
                        self.state = "wait"
                elif self.state == "addr2":
                    # Low address byte of a 10-bit address: only a full match selects the target.
                    self.events.append((cycle, "ADDR2 0x%02x" % self.byte))
                    if self.byte == (self.addr & 0xff):
                        self.sda_drive = True
                        self.first     = True
                    else:
                        self.selected10 = False
                        self.state = "wait"
                elif self.state == "write":
                    self.events.append((cycle, "WR 0x%02x" % self.byte))
                    if self.first:
                        self.ptr = self.byte
                        self.first = False
                    else:
                        self.mem[self.ptr] = self.byte
                        self.ptr = (self.ptr + 1) % len(self.mem)
                    self.sda_drive = True
                else:
                    self.sda_drive = False # Release SDA for the controller ACK/NACK.
            elif self.bit == 9:
                self.bit, self.byte = 0, 0
                self.scl_hold  = self.stretch
                self.sda_drive = False
                load = False
                if self.state == "addr":
                    if self.addr10 and not self.rw:
                        self.state = "addr2" # Write preamble: the low address byte follows.
                    else:
                        self.state = "read" if self.rw else "write"
                        load = (self.state == "read")
                elif self.state == "addr2":
                    self.state = "write"
                    self.selected10 = True
                elif self.state == "read":
                    if self.ack:
                        load = True
                    else:
                        self.state = "wait" # NACK: last byte, wait for STOP/repeated START.
                if load:
                    self.out = self.mem[self.ptr]
                    self.ptr = (self.ptr + 1) % len(self.mem)
                    self.sda_drive = not (self.out >> 7) & 1
            elif self.state == "read":
                self.sda_drive = not (self.out >> (7 - self.bit)) & 1

    @passive
    def generator(self):
        targets  = [self] + self.peers
        cycle    = 0
        prev_scl = 1
        prev_sda = 1
        while True:
            # Wired-AND bus (the PHY and the targets only drive low: pads.*_oe = 1 drives 0).
            scl = int(not (yield self.pads.scl_oe) and not any(t.scl_hold for t in targets))
            sda = int(not (yield self.pads.sda_oe) and not any(t.sda_drive for t in targets))
            yield self.pads.scl_i.eq(scl)
            yield self.pads.sda_i.eq(sda)
            if not self.trace or self.trace[-1][1:] != (scl, sda):
                self.trace.append((cycle, scl, sda))
            for t in targets:
                t._tick(cycle, scl, sda, prev_scl, prev_sda)
            prev_scl, prev_sda = scl, sda
            cycle += 1
            yield

# PHY Stream Driver --------------------------------------------------------------------------------

def phy_transfer(phy, elements, statuses, speed_mode=0, timeout=200000):
    """Send ``elements`` (dicts of ``i2c_core2phy_layout`` fields) to ``phy.sink`` and append each
    status (dict of ``i2c_phy2core_layout`` fields) to ``statuses``."""
    yield phy.speed_mode.storage.eq(speed_mode)
    for _ in range(4):
        yield
    yield phy.active.eq(1)
    yield phy.source.ready.eq(1)
    yield
    expected = len(elements)
    for element in elements:
        for name in ["data", "addr", "addr10", "len_tx", "len_rx", "recover"]:
            yield getattr(phy.sink, name).eq(element.get(name, 0))
        yield phy.sink.valid.eq(1)
        while True:
            yield
            if (yield phy.source.valid):
                statuses.append(dict(
                    data          = (yield phy.source.data),
                    nack          = (yield phy.source.nack),
                    bus_error     = (yield phy.source.bus_error),
                    unfinished_tx = (yield phy.source.unfinished_tx),
                    unfinished_rx = (yield phy.source.unfinished_rx),
                ))
            if (yield phy.sink.ready):
                break
        yield phy.sink.valid.eq(0)
    for _ in range(timeout):
        if len(statuses) >= expected:
            break
        yield
        if (yield phy.source.valid):
            statuses.append(dict(
                data          = (yield phy.source.data),
                nack          = (yield phy.source.nack),
                bus_error     = (yield phy.source.bus_error),
                unfinished_tx = (yield phy.source.unfinished_tx),
                unfinished_rx = (yield phy.source.unfinished_rx),
            ))
    # Let the bus settle (STOP, bus free time).
    for _ in range(256):
        yield

# Master CSR Driver --------------------------------------------------------------------------------

def master_transfer(master, elements, statuses, timeout=200000):
    """Run ``elements`` through the ``LiteI2CMaster`` registers, as software does: set ``active``,
    write ``settings``/``addr``, write ``rxtx`` when ``tx_ready``, then read ``rxtx`` when ``rx_ready``
    for each status. Statuses are appended to ``statuses`` as dicts."""
    status = master._status.fields
    yield master._active.storage.eq(1)
    yield
    for element in elements:
        # Without a CSR bank the field signals are not driven from the storage: drive them directly.
        for name in ["len_tx", "len_rx", "recover", "addr10"]:
            yield getattr(master._settings.fields, name).eq(element.get(name, 0))
        yield master._addr.storage.eq(element.get("addr", 0))
        while not (yield status.tx_ready):
            yield
        yield master._rxtx.r.eq(element.get("data", 0))
        yield master._rxtx.re.eq(1)
        yield
        yield master._rxtx.re.eq(0)
        for _ in range(timeout):
            if (yield status.rx_ready):
                break
            yield
        statuses.append(dict(
            data          = (yield master._rxtx.w),
            nack          = (yield status.nack),
            bus_error     = (yield status.bus_error),
            unfinished_tx = (yield status.tx_unfinished),
            unfinished_rx = (yield status.rx_unfinished),
        ))
        yield master._rxtx.we.eq(1)
        yield
        yield master._rxtx.we.eq(0)
        yield
    yield master._active.storage.eq(0)
    # Let the bus settle (STOP, bus free time).
    for _ in range(256):
        yield
