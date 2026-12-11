#!/usr/bin/env python3
#
# Copyright (c) 2021 Hans Baier <hansfbaier@gmail.com>
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
"""
    synchronous shift register: bits appear in the output at the next
                                clock cycle

    ``InputShiftRegister`` shifts bits in; ``OutputShiftRegister`` shifts a
    word out LSB first.  The output register supports early acceptance of a
    following word (bounded by ``in_flight``), reports the accepted/valid
    handshake, exposes the consumed-bit strobe and the start/end of the word
    that is on the wire, and lets an unfinished word be cancelled on its own.
"""
from amaranth import Elaboratable, Signal, Module, Cat, Mux
from amaranth.sim import Simulator
import unittest
from ..test     import GatewareTestCase, sync_test_case

# pylint: disable=too-few-public-methods
class InputShiftRegister(Elaboratable):
    """shift register with given depth in bits"""
    def __init__(self, depth):
        self.enable_in = Signal()
        self.bit_in    = Signal()
        self.clear_in  = Signal()
        self.value_out = Signal(depth)

    def elaborate(self, platform) -> Module:
        """build the module"""
        m = Module()

        with m.If(self.clear_in):
            m.d.sync += self.value_out.eq(0)
        with m.Elif(self.enable_in):
            m.d.sync += self.value_out.eq((self.value_out << 1) | self.bit_in)

        return m

# pylint: disable=too-few-public-methods
class OutputShiftRegister(Elaboratable):
    """Shift register that presents one bit per ``enable_in`` cycle, LSB first.

    A word offered on ``value_in`` while ``we_in`` is asserted is taken when
    ``ready_out`` is high; ``word_accepted`` reports that handshake.  When the
    register is idle the offered word becomes the word that is shifted out
    immediately (the first bit appears on ``bit_out`` one cycle later, exactly
    as before).  When a word is already being shifted out, an offered word is
    kept in an in-flight slot instead of replacing the current word, so the
    remaining bits of the current word keep their value and their bit position
    across pauses.  A buffered successor is announced by ``next_valid_out``
    and starts on the cycle after the last bit of the current word has
    actually been consumed - there is no fixed gap between consecutive words.

    ``in_flight`` sets how many words may be outstanding at once (the word
    currently on the wire plus the successors that may be accepted early); it
    defaults to two.  Storage is fixed by that number, no matter how long the
    register is paused or how long consecutive bits keep the same value.

    Each consumed bit is signalled by ``bit_consumed`` for exactly the cycles
    in which it is shifted out, independent of the bit's value.  ``word_start``
    and ``word_end`` mark the first bit and the last not-yet-consumed bit of
    the word that is currently on ``bit_out``, and ``bit_index_out`` gives its
    position inside the word.  ``occupancy_out`` reports how many in-flight
    slots are currently used.  All of these outputs, including ``valid_out``
    and ``bit_out`` itself, stay stable while ``enable_in`` is low.

    ``cancel_in`` drops what is left of the word that is currently being
    shifted out (already consumed bits are not affected) and lets a buffered
    successor start right away.  ``cancel_next_in`` drops only the most
    recently accepted, still buffered successor.  Both are independent:
    cancelling one word never discards the other one.

    ``rotate=True`` keeps the legacy free running behaviour: ``we_in`` always
    replaces the value, ``enable_in`` rotates it, and the in-flight/cancel
    inputs are ignored.  The status outputs then describe the rotating word as
    an endless stream.
    """
    def __init__(self, depth, rotate=False, in_flight=2):
        if in_flight < 1:
            raise ValueError("in_flight must be at least 1")

        self.depth     = depth
        self.rotate    = rotate
        self.in_flight = in_flight

        self.enable_in = Signal()
        self.we_in     = Signal()
        self.bit_out   = Signal()
        self.value_in  = Signal(depth)

        # Word handshake / status.
        self.valid_out         = Signal()
        self.ready_out         = Signal()
        self.word_accepted     = Signal()
        self.next_valid_out    = Signal()
        self.pending_valid_out = self.next_valid_out
        self.occupancy_out     = Signal(range(0, in_flight + 1))

        # Bit position / progress.
        self.bit_consumed     = Signal()
        self.word_start       = Signal()
        self.word_end         = Signal()
        self.first_bit_out    = self.word_start
        self.last_bit_out     = self.word_end
        self.bit_index_out    = Signal(range(0, max(2, depth)))

        # Explicit cancellation of unfinished words.
        self.cancel_in         = Signal()
        self.cancel_next_in    = Signal()
        self.cancel_pending_in = self.cancel_next_in

    def elaborate(self, platform) -> Module:
        """build the module"""
        m = Module()

        if self.rotate:
            value = Signal.like(self.value_in)
            m.d.comb += self.bit_out.eq(value[0])

            with m.If(self.we_in):
                m.d.sync += value.eq(self.value_in)
            with m.Elif(self.enable_in):
                m.d.sync += value.eq(Cat(value[1:], value[0]))

            m.d.comb += [
                self.valid_out      .eq(1),
                self.ready_out      .eq(1),
                self.word_accepted  .eq(self.we_in),
                self.next_valid_out .eq(0),
                self.occupancy_out  .eq(1),
                self.bit_consumed   .eq(self.enable_in),
                self.word_start     .eq(0),
                self.word_end       .eq(0),
                self.bit_index_out  .eq(0),
            ]
            return m

        capacity = self.in_flight

        # In-flight storage.  Slot 0 is the word currently on the wire; the
        # remaining slots hold words that were accepted early, in order.
        slots          = [Signal(self.depth, name=f"word_{index}") for index in range(capacity)]
        count          = Signal(range(0, capacity + 1))
        remaining      = Signal(range(0, self.depth + 1))

        # Next-state values, kept combinational so the accept path can see
        # where a retiring head leaves the queue.
        next_slots     = [Signal(self.depth) for _ in range(capacity)]
        next_count     = Signal(range(0, capacity + 1))
        next_remaining = Signal(range(0, self.depth + 1))

        head_present = Signal()
        m.d.comb += head_present.eq(count != 0)

        # A bit is consumed on every enabled cycle of a live word; an explicit
        # cancel aborts the word instead of consuming another bit.
        consume = Signal()
        m.d.comb += consume.eq(self.enable_in & head_present & ~self.cancel_in)

        # The head word retires when it is cancelled or when its last bit has
        # just been consumed.  The buffered successor (if any) takes over.
        drop_head = Signal()
        m.d.comb += drop_head.eq(head_present & (self.cancel_in | (consume & (remaining == 1))))

        # Cancelling a buffered successor removes the most recently accepted
        # one; a lone head word is not a "next" word and is left alone.
        drop_tail = Signal()
        m.d.comb += drop_tail.eq(self.cancel_next_in & (count >= 2))

        # Words kept by this cycle's drops.  This is also the number of slots
        # that a newly offered word may be inserted into.
        base_count = Signal(range(0, capacity + 1))
        m.d.comb += base_count.eq(count - drop_head - drop_tail)

        m.d.comb += [
            self.valid_out     .eq(head_present),
            self.ready_out     .eq(base_count != capacity),
            self.word_accepted .eq(self.we_in & self.ready_out),
            self.next_valid_out.eq(count >= 2),
            self.occupancy_out .eq(count),
            self.bit_consumed  .eq(consume),
            self.bit_out       .eq(Mux(head_present, slots[0][0], 0)),
            self.word_start    .eq(head_present & (remaining == self.depth)),
            self.word_end      .eq(head_present & (remaining == 1)),
            self.bit_index_out .eq(Mux(head_present, self.depth - remaining, 0)),
        ]

        # Shift the in-flight words down by one when the head retires.
        for index in range(capacity):
            with m.If(drop_head):
                m.d.comb += next_slots[index].eq(slots[index + 1] if index + 1 < capacity else 0)
            with m.Else():
                m.d.comb += next_slots[index].eq(slots[index])

        # Ordinary shift: move to the next bit of the current word.
        with m.If(consume & ~drop_head):
            m.d.comb += next_slots[0].eq(slots[0] >> 1)

        # The first free slot (after this cycle's drops) is where an accepted
        # word lands; dropping the buffered successor clears that same slot.
        for index in range(capacity):
            with m.If(base_count == index):
                with m.If(self.word_accepted):
                    m.d.comb += next_slots[index].eq(self.value_in)
                with m.Elif(drop_tail):
                    m.d.comb += next_slots[index].eq(0)

        m.d.comb += next_count.eq(base_count + self.word_accepted)

        # The bit counter belongs to the head word only; every other slot
        # holds a complete word.
        with m.If(drop_head):
            with m.If(base_count != 0):
                m.d.comb += next_remaining.eq(self.depth)
            with m.Elif(self.word_accepted):
                m.d.comb += next_remaining.eq(self.depth)
            with m.Else():
                m.d.comb += next_remaining.eq(0)
        with m.Elif(head_present):
            m.d.comb += next_remaining.eq(Mux(consume, remaining - 1, remaining))
        with m.Else():
            m.d.comb += next_remaining.eq(Mux(self.word_accepted, self.depth, 0))

        m.d.sync += [slot.eq(next) for slot, next in zip(slots, next_slots)]
        m.d.sync += [
            count    .eq(next_count),
            remaining.eq(next_remaining),
        ]

        return m

class InputShiftRegisterTest(GatewareTestCase):
    FRAGMENT_UNDER_TEST = InputShiftRegister
    FRAGMENT_ARGUMENTS = {'depth': 8}

    @sync_test_case
    def test_basic(self):
        dut = self.dut
        yield dut.enable_in.eq(0)
        yield
        self.assertEqual((yield dut.value_out), 0)
        yield dut.bit_in.eq(1)
        yield
        self.assertEqual((yield dut.value_out), 0)
        yield dut.bit_in.eq(0)
        yield
        self.assertEqual((yield dut.value_out), 0)
        yield dut.bit_in.eq(1)
        yield
        self.assertEqual((yield dut.value_out), 0)
        yield dut.bit_in.eq(1)
        yield
        yield dut.bit_in.eq(0)
        yield
        self.assertEqual((yield dut.value_out), 0)
        yield dut.bit_in.eq(1)
        yield dut.enable_in.eq(1)
        yield
        yield dut.enable_in.eq(0)
        yield
        self.assertEqual((yield dut.value_out), 1)
        yield dut.enable_in.eq(1)
        yield
        self.assertEqual((yield dut.value_out), 0b1)
        yield dut.bit_in.eq(0)
        yield
        self.assertEqual((yield dut.value_out), 0b11)
        yield dut.bit_in.eq(1)
        yield
        self.assertEqual((yield dut.value_out), 0b110)
        yield dut.bit_in.eq(1)
        yield
        self.assertEqual((yield dut.value_out), 0b1101)
        yield dut.bit_in.eq(0)
        yield
        self.assertEqual((yield dut.value_out), 0b11011)
        yield dut.bit_in.eq(1)
        yield
        self.assertEqual((yield dut.value_out), 0b110110)
        yield dut.enable_in.eq(0)
        yield
        self.assertEqual((yield dut.value_out), 0b1101101)
        yield
        self.assertEqual((yield dut.value_out), 0b1101101)
        yield
        self.assertEqual((yield dut.value_out), 0b1101101)
        yield dut.enable_in.eq(1)
        for _ in range(13):
            yield dut.bit_in.eq(1)
            yield
            yield dut.bit_in.eq(0)
            yield
            yield dut.bit_in.eq(1)
            yield
            yield dut.bit_in.eq(0)
            yield

class OutputShiftRegisterTest(GatewareTestCase):
    FRAGMENT_UNDER_TEST = OutputShiftRegister
    FRAGMENT_ARGUMENTS = {'depth': 8, 'rotate': True}

    # Function to right
    # rotate n by d bits
    @staticmethod
    def rightRotate(n, d):
        # In n>>d, first d bits are 0.
        # To put last 3 bits of at
        # first, do bitwise or of n>>d
        # with n <<(8 - d)
        return (n >> d)|(n << (8 - d)) & 0xFF

    @sync_test_case
    def test_basic(self):
        dut = self.dut
        yield dut.enable_in.eq(0)
        value = 0xaa
        yield dut.value_in.eq(value)
        yield dut.we_in.eq(1)
        yield
        self.assertEqual((yield dut.bit_out), 0)

        yield dut.we_in.eq(0)
        yield
        self.assertEqual((yield dut.bit_out), 0)

        yield
        self.assertEqual((yield dut.bit_out), 0)

        yield dut.enable_in.eq(1)
        yield
        self.assertEqual((yield dut.bit_out), value & 0x1)
        value = self.rightRotate(value, 1)

        yield
        self.assertEqual((yield dut.bit_out), value & 0x1)
        value = self.rightRotate(value, 1)

        yield
        self.assertEqual((yield dut.bit_out), value & 0x1)
        value = self.rightRotate(value, 1)

        yield
        self.assertEqual((yield dut.bit_out), value & 0x1)
        value = self.rightRotate(value, 1)

        yield
        self.assertEqual((yield dut.bit_out), value & 0x1)
        value = self.rightRotate(value, 1)

        yield dut.enable_in.eq(0)
        yield
        yield
        yield
        yield dut.enable_in.eq(1)
        yield
        yield
        yield dut.value_in.eq(0x55)
        yield dut.we_in.eq(1)
        yield
        yield dut.we_in.eq(0)
        yield
        yield
        yield

        yield dut.we_in.eq(1)
        value = 0b10000000
        yield dut.value_in.eq(value)
        yield

        yield dut.we_in.eq(0)

        for _ in range(13):
            yield
            self.assertEqual((yield dut.bit_out), value & 0x1)
            value = self.rightRotate(value, 1)

        yield dut.we_in.eq(1)
        yield dut.value_in.eq(0)
        yield
        yield dut.we_in.eq(0)
        self.assertEqual((yield dut.bit_out), 0)

        yield
        self.assertEqual((yield dut.bit_out), 0)

        yield
        self.assertEqual((yield dut.bit_out), 0)

        yield
        self.assertEqual((yield dut.bit_out), 0)


class OutputShiftRegisterHandshakeTest(unittest.TestCase):
    """Behavioural tests for the buffered output shift register.

    These use an asynchronous testbench so that every assertion observes the
    register state after the clock edge, independent of scheduler ordering.
    """
    SETTLE = 1e-7

    @staticmethod
    def bit_list(value, depth):
        return [(value >> index) & 1 for index in range(depth)]

    def run_testbench(self, dut, body):
        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(body)
        sim.run()

    def test_pause_keeps_pending_bit_and_announces_next_word(self):
        dut = OutputShiftRegister(4)

        async def body(ctx):
            ctx.set(dut.enable_in, 1)
            ctx.set(dut.we_in, 1)
            ctx.set(dut.value_in, 0b1001)
            await ctx.tick()

            self.assertEqual(ctx.get(dut.bit_out), 1)
            self.assertEqual(ctx.get(dut.valid_out), 1)
            self.assertEqual(ctx.get(dut.word_start), 1)
            self.assertEqual(ctx.get(dut.bit_index_out), 0)

            # Consume two bits, then pause.
            ctx.set(dut.we_in, 0)
            await ctx.tick()
            await ctx.tick()
            ctx.set(dut.enable_in, 0)
            await ctx.delay(self.SETTLE)

            pending_bit = ctx.get(dut.bit_out)
            pending_index = ctx.get(dut.bit_index_out)
            self.assertEqual(pending_bit, 0)
            self.assertEqual(pending_index, 2)

            # Offer the next word while the receiver is not consuming: it is
            # accepted, but the pending bit of the old word must be preserved.
            ctx.set(dut.we_in, 1)
            ctx.set(dut.value_in, 0b0111)
            await ctx.delay(self.SETTLE)
            self.assertEqual(ctx.get(dut.word_accepted), 1)
            await ctx.tick()
            ctx.set(dut.we_in, 0)

            self.assertEqual(ctx.get(dut.bit_out), pending_bit)
            self.assertEqual(ctx.get(dut.bit_index_out), pending_index)
            self.assertEqual(ctx.get(dut.valid_out), 1)
            self.assertEqual(ctx.get(dut.next_valid_out), 1)

            # The published bit, validity and word identity are held for the
            # whole pause.
            for _ in range(5):
                await ctx.tick()
                self.assertEqual(ctx.get(dut.bit_out), 0)
                self.assertEqual(ctx.get(dut.valid_out), 1)
                self.assertEqual(ctx.get(dut.next_valid_out), 1)
                self.assertEqual(ctx.get(dut.bit_index_out), 2)
                self.assertEqual(ctx.get(dut.bit_consumed), 0)

            # Resume: the remaining bits of the old word come out first ...
            ctx.set(dut.enable_in, 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.bit_out), 1)
            self.assertEqual(ctx.get(dut.bit_index_out), 3)
            self.assertEqual(ctx.get(dut.word_end), 1)

            # ... and the prefetched word starts on the very next cycle.
            await ctx.tick()
            self.assertEqual(ctx.get(dut.bit_out), 1)
            self.assertEqual(ctx.get(dut.valid_out), 1)
            self.assertEqual(ctx.get(dut.word_start), 1)
            self.assertEqual(ctx.get(dut.next_valid_out), 0)

            for expected in self.bit_list(0b0111, 4)[1:]:
                await ctx.tick()
                self.assertEqual(ctx.get(dut.bit_out), expected)
                self.assertEqual(ctx.get(dut.bit_consumed), 1)

            await ctx.tick()
            self.assertEqual(ctx.get(dut.valid_out), 0)

        self.run_testbench(dut, body)

    def test_continuous_words_stream_without_gap(self):
        for depth in (4, 8, 16, 32):
            mask = (1 << depth) - 1
            words = [0xA5 & mask, 0x5A & mask, mask, 0]
            dut = OutputShiftRegister(depth)
            accepted = []
            stream = []

            async def body(ctx, dut=dut, words=words, accepted=accepted, stream=stream, depth=depth):
                ctx.set(dut.enable_in, 1)
                offered = 0
                for _ in range(len(words) * depth + 3 * depth):
                    if offered < len(words):
                        ctx.set(dut.we_in, 1)
                        ctx.set(dut.value_in, words[offered])
                    else:
                        ctx.set(dut.we_in, 0)
                    await ctx.delay(self.SETTLE)
                    if ctx.get(dut.word_accepted):
                        accepted.append(words[offered])
                        offered += 1
                    await ctx.tick()
                    if ctx.get(dut.valid_out):
                        stream.append(ctx.get(dut.bit_out))

            self.run_testbench(dut, body)

            self.assertEqual(accepted, words, f"depth={depth}")
            expected = [bit for word in words for bit in self.bit_list(word, depth)]
            self.assertEqual(stream[:len(expected)], expected, f"depth={depth}")

    def test_repeated_bits_are_each_acknowledged(self):
        for word in (0b0000, 0b1111):
            dut = OutputShiftRegister(4)
            consumption = []

            async def body(ctx, dut=dut, word=word, consumption=consumption):
                ctx.set(dut.enable_in, 1)
                ctx.set(dut.we_in, 1)
                ctx.set(dut.value_in, word)
                await ctx.tick()
                ctx.set(dut.we_in, 0)
                for _ in range(6):
                    consumption.append((ctx.get(dut.bit_out), ctx.get(dut.bit_consumed)))
                    await ctx.tick()

            self.run_testbench(dut, body)

            self.assertEqual(consumption[:4], [((word >> i) & 1, 1) for i in range(4)])
            self.assertEqual(consumption[4], (0, 0), "a completed word must not be re-consumed")
            self.assertEqual(consumption[5], (0, 0))

    def test_cancel_current_word_lets_prefetched_word_start(self):
        dut = OutputShiftRegister(4)

        async def body(ctx):
            ctx.set(dut.enable_in, 1)
            ctx.set(dut.we_in, 1)
            ctx.set(dut.value_in, 0b1011)
            await ctx.tick()
            ctx.set(dut.we_in, 0)
            await ctx.tick()

            ctx.set(dut.enable_in, 0)
            ctx.set(dut.we_in, 1)
            ctx.set(dut.value_in, 0b0011)
            await ctx.delay(self.SETTLE)
            self.assertEqual(ctx.get(dut.word_accepted), 1)
            await ctx.tick()
            ctx.set(dut.we_in, 0)
            self.assertEqual(ctx.get(dut.next_valid_out), 1)

            # Cancel the word on the wire; the prefetched word takes over at
            # once, starting from its own first bit.
            ctx.set(dut.cancel_in, 1)
            await ctx.tick()
            ctx.set(dut.cancel_in, 0)
            self.assertEqual(ctx.get(dut.next_valid_out), 0)
            self.assertEqual(ctx.get(dut.valid_out), 1)
            self.assertEqual(ctx.get(dut.word_start), 1)
            self.assertEqual(ctx.get(dut.bit_index_out), 0)
            self.assertEqual(ctx.get(dut.bit_out), 1)

            ctx.set(dut.enable_in, 1)
            for index, expected in enumerate(self.bit_list(0b0011, 4)):
                if index:
                    await ctx.tick()
                self.assertEqual(ctx.get(dut.bit_out), expected)
                self.assertEqual(ctx.get(dut.bit_index_out), index)
                self.assertEqual(ctx.get(dut.bit_consumed), 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.valid_out), 0)

        self.run_testbench(dut, body)

    def test_cancel_prefetched_word_keeps_current_word(self):
        dut = OutputShiftRegister(4)

        async def body(ctx):
            ctx.set(dut.enable_in, 1)
            ctx.set(dut.we_in, 1)
            ctx.set(dut.value_in, 0b1011)
            await ctx.tick()
            ctx.set(dut.we_in, 0)
            await ctx.tick()

            ctx.set(dut.enable_in, 0)
            ctx.set(dut.we_in, 1)
            ctx.set(dut.value_in, 0b0011)
            await ctx.delay(self.SETTLE)
            self.assertEqual(ctx.get(dut.word_accepted), 1)
            await ctx.tick()
            ctx.set(dut.we_in, 0)
            self.assertEqual(ctx.get(dut.next_valid_out), 1)

            # Drop only the prefetched word; the current word keeps going
            # from exactly the bit position it had reached.
            ctx.set(dut.cancel_next_in, 1)
            await ctx.tick()
            ctx.set(dut.cancel_next_in, 0)
            self.assertEqual(ctx.get(dut.next_valid_out), 0)
            self.assertEqual(ctx.get(dut.valid_out), 1)
            self.assertEqual(ctx.get(dut.bit_index_out), 1)
            self.assertEqual(ctx.get(dut.bit_out), 1)

            ctx.set(dut.enable_in, 1)
            for index in range(1, 4):
                if index > 1:
                    await ctx.tick()
                self.assertEqual(ctx.get(dut.bit_out), self.bit_list(0b1011, 4)[index])
                self.assertEqual(ctx.get(dut.bit_index_out), index)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.valid_out), 0)
            self.assertEqual(ctx.get(dut.next_valid_out), 0)

        self.run_testbench(dut, body)

    def test_acceptance_is_bounded_by_one_prefetched_word(self):
        dut = OutputShiftRegister(4)

        async def body(ctx):
            ctx.set(dut.enable_in, 1)
            self.assertEqual(ctx.get(dut.ready_out), 1)

            # First word goes straight onto the wire.
            ctx.set(dut.we_in, 1)
            ctx.set(dut.value_in, 0b1000)
            await ctx.delay(self.SETTLE)
            self.assertEqual(ctx.get(dut.word_accepted), 1)
            await ctx.tick()

            # Second word fills the prefetch slot.
            ctx.set(dut.value_in, 0b0100)
            await ctx.delay(self.SETTLE)
            self.assertEqual(ctx.get(dut.word_accepted), 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.next_valid_out), 1)

            # A third word is refused while both in-flight slots are occupied.
            ctx.set(dut.value_in, 0b0010)
            refused = 0
            while True:
                await ctx.delay(self.SETTLE)
                if ctx.get(dut.ready_out):
                    break
                self.assertEqual(ctx.get(dut.word_accepted), 0)
                self.assertEqual(ctx.get(dut.next_valid_out), 1)
                refused += 1
                self.assertLess(refused, 4)
                await ctx.tick()
            self.assertGreater(refused, 0, "the third word must wait for a free slot")

            # On the cycle where the head word retires, the prefetched word is
            # promoted, which frees the slot again for the held word.
            await ctx.delay(self.SETTLE)
            self.assertEqual(ctx.get(dut.ready_out), 1)
            self.assertEqual(ctx.get(dut.word_accepted), 1)
            await ctx.tick()

            # The held word is now the announced successor of the promoted
            # word, so no more than one word is ever in the prefetch slot.
            self.assertEqual(ctx.get(dut.next_valid_out), 1)
            self.assertEqual(ctx.get(dut.valid_out), 1)
            self.assertEqual(ctx.get(dut.bit_index_out), 0)
            self.assertEqual(ctx.get(dut.bit_out), 0)

        self.run_testbench(dut, body)

    def test_in_flight_capacity_bounds_early_acceptance(self):
        for capacity in (1, 2, 3, 4):
            dut = OutputShiftRegister(4, in_flight=capacity)
            accepted = []
            stream = []

            async def body(ctx, dut=dut, capacity=capacity, accepted=accepted, stream=stream):
                # With the receiver paused, only `capacity` words may be taken;
                # every further offer is held off and never overwrites them.
                ctx.set(dut.enable_in, 0)
                ctx.set(dut.we_in, 1)
                for value in range(1, capacity + 4):
                    ctx.set(dut.value_in, value)
                    await ctx.delay(self.SETTLE)
                    self.assertLessEqual(ctx.get(dut.occupancy_out), capacity)
                    if ctx.get(dut.word_accepted):
                        accepted.append(value)
                    await ctx.tick()

                # Resume: the accepted words come out in order, none merged or
                # dropped, each consumed bit being the one reported on the wire.
                ctx.set(dut.enable_in, 1)
                for _ in range(len(accepted) * 4 + 4):
                    await ctx.delay(self.SETTLE)
                    if ctx.get(dut.valid_out):
                        stream.append(ctx.get(dut.bit_out))
                    await ctx.tick()

            self.run_testbench(dut, body)

            self.assertEqual(accepted, list(range(1, capacity + 1)), f"capacity={capacity}")
            expected = [bit for word in accepted for bit in self.bit_list(word, 4)]
            self.assertEqual(stream[:len(expected)], expected, f"capacity={capacity}")

    def test_single_word_configuration_only_holds_one_word(self):
        dut = OutputShiftRegister(4, in_flight=1)

        async def body(ctx):
            ctx.set(dut.enable_in, 1)
            ctx.set(dut.we_in, 1)
            ctx.set(dut.value_in, 0b1100)
            await ctx.delay(self.SETTLE)
            self.assertEqual(ctx.get(dut.word_accepted), 1)
            await ctx.tick()

            # With a capacity of one the register behaves like the original
            # single-word register: it is not ready while a word is on the
            # wire, and the word in progress is never overwritten.
            ctx.set(dut.value_in, 0b0011)
            for index in range(1, 4):
                await ctx.delay(self.SETTLE)
                self.assertEqual(ctx.get(dut.next_valid_out), 0)
                if index < 3:
                    self.assertEqual(ctx.get(dut.ready_out), 0)
                    self.assertEqual(ctx.get(dut.word_accepted), 0)
                await ctx.tick()
                self.assertEqual(ctx.get(dut.bit_out), self.bit_list(0b1100, 4)[index])

            # On the cycle of the last bit the slot frees up again.
            await ctx.delay(self.SETTLE)
            self.assertEqual(ctx.get(dut.ready_out), 1)
            self.assertEqual(ctx.get(dut.word_accepted), 1)

        self.run_testbench(dut, body)

    def test_rotate_mode_keeps_legacy_behaviour(self):
        dut = OutputShiftRegister(8, rotate=True)

        async def body(ctx):
            ctx.set(dut.enable_in, 1)
            ctx.set(dut.we_in, 1)
            ctx.set(dut.value_in, 0x81)
            await ctx.tick()
            ctx.set(dut.we_in, 0)

            for _ in range(4):
                await ctx.tick()

            # A write while running still replaces the value immediately, as
            # the legacy free running mode did.
            ctx.set(dut.we_in, 1)
            ctx.set(dut.value_in, 0x01)
            await ctx.tick()
            ctx.set(dut.we_in, 0)
            self.assertEqual(ctx.get(dut.bit_out), 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.bit_out), 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.bit_out), 0)
            # ... and the word keeps rotating rather than emptying out.
            for _ in range(6):
                await ctx.tick()
            self.assertEqual(ctx.get(dut.bit_out), 1)

        self.run_testbench(dut, body)
