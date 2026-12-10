# amaranth: UnusedElaboratable=no

import unittest
from amaranth import *
from amaranth.lib.wiring import *
from amaranth.sim import *

from amaranth_soc import event


class SourceSignatureTestCase(unittest.TestCase):
    def test_level(self):
        sig = event.Source.Signature(trigger="level")
        self.assertEqual(sig.trigger, event.Source.Trigger.LEVEL)

    def test_rise(self):
        sig = event.Source.Signature(trigger="rise")
        self.assertEqual(sig.trigger, event.Source.Trigger.RISE)

    def test_fall(self):
        sig = event.Source.Signature(trigger="fall")
        self.assertEqual(sig.trigger, event.Source.Trigger.FALL)

    def test_create(self):
        sig = event.Source.Signature(trigger="level")
        src = sig.create(path=("foo", "bar"))
        self.assertIsInstance(src, event.Source)
        self.assertEqual(src.trigger, event.Source.Trigger.LEVEL)
        self.assertEqual(src.trg.name, "foo__bar__trg")
        self.assertEqual(src.signature, sig)

    def test_eq(self):
        self.assertEqual(event.Source.Signature(trigger="level"), event.Source.Signature())
        self.assertEqual(event.Source.Signature(trigger="level"),
                         event.Source.Signature(trigger=event.Source.Trigger.LEVEL))
        # different trigger mode
        self.assertNotEqual(event.Source.Signature(trigger="level"),
                            event.Source.Signature(trigger="rise"))
        self.assertNotEqual(event.Source.Signature(trigger="level"),
                            event.Source.Signature(trigger="fall"))
        self.assertNotEqual(event.Source.Signature(trigger="rise"),
                            event.Source.Signature(trigger="fall"))

    def test_trigger_wrong(self):
        with self.assertRaisesRegex(ValueError, r"'foo' is not a valid Source.Trigger"):
            src = event.Source.Signature(trigger="foo")


class SourceTestCase(unittest.TestCase):
    def test_simple(self):
        src = event.Source(trigger="level", path=("foo", "bar"))
        self.assertIsInstance(src, event.Source)
        self.assertEqual(src.trigger, event.Source.Trigger.LEVEL)
        self.assertEqual(src.trg.name, "foo__bar__trg")

    def test_set_map(self):
        src = event.Source()
        event_map = event.EventMap()
        src.event_map = event_map
        self.assertIs(src.event_map, event_map)

    def test_get_map_none(self):
        src = event.Source()
        with self.assertRaisesRegex(AttributeError,
                r"event\.Source\(.*\) does not have an event map"):
            src.event_map

    def test_get_map_frozen(self):
        src = event.Source()
        src.event_map = event.EventMap()
        with self.assertRaisesRegex(ValueError,
                r"Event map has been frozen\. Cannot add source"):
            src.event_map.add(event.Source.Signature().create())

    def test_set_wrong_map(self):
        src = event.Source()
        with self.assertRaisesRegex(TypeError,
                r"Event map must be an instance of EventMap, not 'foo'"):
            src.event_map = "foo"


class EventMapTestCase(unittest.TestCase):
    def test_add(self):
        src_0 = event.Source(path=("src_0",))
        src_1 = event.Source(path=("src_1",))
        event_map = event.EventMap()
        event_map.add(src_0)
        event_map.add(src=src_1)
        self.assertTrue(id(src_0) in event_map._sources)
        self.assertTrue(id(src_1) in event_map._sources)

    def test_add_wrong(self):
        event_map = event.EventMap()
        with self.assertRaisesRegex(TypeError,
                r"Event source must be an instance of event.Source, not 'foo'"):
            event_map.add("foo")

    def test_add_wrong_frozen(self):
        event_map = event.EventMap()
        event_map.freeze()
        with self.assertRaisesRegex(ValueError,
                r"Event map has been frozen. Cannot add source"):
            event_map.add(event.Source.Signature().create())

    def test_size(self):
        event_map = event.EventMap()
        event_map.add(event.Source())
        event_map.add(event.Source())
        self.assertEqual(event_map.size, 2)

    def test_index(self):
        src_0 = event.Source()
        src_1 = event.Source()
        event_map = event.EventMap()
        event_map.add(src_0)
        event_map.add(src_1)
        self.assertEqual(event_map.index(src_0), 0)
        self.assertEqual(event_map.index(src=src_1), 1)

    def test_index_add_twice(self):
        src = event.Source()
        event_map = event.EventMap()
        event_map.add(src)
        event_map.add(src)
        self.assertEqual(event_map.index(src), 0)
        self.assertEqual(event_map.size, 1)

    def test_index_wrong(self):
        event_map = event.EventMap()
        with self.assertRaisesRegex(TypeError,
                r"Event source must be an instance of event.Source, not 'foo'"):
            event_map.index("foo")

    def test_index_not_found(self):
        src = event.Source()
        event_map = event.EventMap()
        with self.assertRaises(KeyError):
            event_map.index(src)

    def test_iter_sources(self):
        src_0 = event.Source()
        src_1 = event.Source()
        event_map = event.EventMap()
        event_map.add(src_0)
        event_map.add(src_1)
        self.assertEqual(list(event_map.sources()), [
            (src_0, 0),
            (src_1, 1),
        ])


class MonitorTestCase(unittest.TestCase):
    def test_simple(self):
        sub_0 = event.Source(path=("sub_0",))
        sub_1 = event.Source(path=("sub_1",))
        event_map = event.EventMap()
        event_map.add(sub_0)
        event_map.add(sub_1)
        dut = event.Monitor(event_map, trigger="rise")
        self.assertIs(dut.src.event_map, event_map)
        self.assertEqual(dut.src.trigger, event.Source.Trigger.RISE)
        self.assertEqual(len(dut.enable), 2)
        self.assertEqual(len(dut.pending), 2)
        self.assertEqual(len(dut.clear), 2)

    def test_event_map_wrong(self):
        with self.assertRaisesRegex(TypeError,
                r"Event map must be an instance of EventMap, not 'foo'"):
            dut = event.Monitor(event_map="foo")

    def test_events(self):
        sub_0 = event.Source(trigger="level", path=("sub_0",))
        sub_1 = event.Source(trigger="rise",  path=("sub_1",))
        sub_2 = event.Source(trigger="fall",  path=("sub_2",))
        event_map = event.EventMap()
        event_map.add(sub_0)
        event_map.add(sub_1)
        event_map.add(sub_2)
        dut = event.Monitor(event_map)

        async def testbench(ctx):
            ctx.set(sub_0.i, 1)
            ctx.set(sub_1.i, 0)
            ctx.set(sub_2.i, 1)
            await ctx.tick()
            self.assertEqual(ctx.get(sub_0.trg), 1)
            self.assertEqual(ctx.get(sub_1.trg), 0)
            self.assertEqual(ctx.get(sub_2.trg), 0)
            self.assertEqual(ctx.get(dut.pending), 0b001)
            self.assertEqual(ctx.get(dut.src.i), 0)

            ctx.set(dut.enable, 0b111)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.src.i), 1)

            ctx.set(dut.clear, 0b001)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.pending), 0b001)
            self.assertEqual(ctx.get(dut.src.i), 1)

            ctx.set(sub_0.i, 0)
            self.assertEqual(ctx.get(sub_0.trg), 0)
            self.assertEqual(ctx.get(sub_1.trg), 0)
            self.assertEqual(ctx.get(sub_2.trg), 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.pending), 0b000)
            self.assertEqual(ctx.get(dut.src.i), 0)

            ctx.set(sub_1.i, 1)
            self.assertEqual(ctx.get(sub_0.trg), 0)
            self.assertEqual(ctx.get(sub_1.trg), 1)
            self.assertEqual(ctx.get(sub_2.trg), 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.pending), 0b010)
            self.assertEqual(ctx.get(dut.src.i), 1)

            ctx.set(sub_2.i, 0)
            self.assertEqual(ctx.get(sub_0.trg), 0)
            self.assertEqual(ctx.get(sub_1.trg), 0)
            self.assertEqual(ctx.get(sub_2.trg), 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.pending), 0b110)
            self.assertEqual(ctx.get(dut.src.i), 1)

            ctx.set(dut.clear, 0b110)
            self.assertEqual(ctx.get(sub_0.trg), 0)
            self.assertEqual(ctx.get(sub_1.trg), 0)
            self.assertEqual(ctx.get(sub_2.trg), 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.pending), 0b000)
            self.assertEqual(ctx.get(dut.src.i), 0)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        with sim.write_vcd(vcd_file="test.vcd"):
            sim.run()


class ArbiterTestCase(unittest.TestCase):
    def test_simple(self):
        sub_0 = event.Source(path=("sub_0",))
        sub_1 = event.Source(path=("sub_1",))
        event_map = event.EventMap()
        event_map.add(sub_0)
        event_map.add(sub_1)
        dut = event.Arbiter(event_map)
        self.assertEqual(len(dut.enable), 2)
        self.assertEqual(len(dut.pending), 2)
        self.assertEqual(len(dut.in_service), 2)
        self.assertEqual(len(dut.ack), 2)

    def test_event_map_wrong(self):
        with self.assertRaisesRegex(TypeError,
                r"Event map must be an instance of EventMap, not 'foo'"):
            event.Arbiter(event_map="foo")

    def test_empty_map(self):
        dut = event.Arbiter(event.EventMap())

        async def testbench(ctx):
            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.claim_valid), 0)
            self.assertEqual(ctx.get(dut.irq), 0)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def _make(self, triggers):
        event_map = event.EventMap()
        sources = []
        for index, trigger in enumerate(triggers):
            source = event.Source(trigger=trigger, path=(f"sub_{index}",))
            event_map.add(source)
            sources.append(source)
        return event_map, sources

    def test_round_robin_fairness(self):
        event_map, sources = self._make(["level"] * 8)
        dut = event.Arbiter(event_map)

        async def testbench(ctx):
            ctx.set(dut.enable, 0xFF)
            for source in sources:
                ctx.set(source.i, 1)
            await ctx.tick()

            order = []
            for _ in range(16):
                ctx.set(dut.claim_stb, 1)
                await ctx.tick()
                ctx.set(dut.claim_stb, 0)
                index = ctx.get(dut.claim_index)
                self.assertEqual(ctx.get(dut.claim_valid), 1)
                order.append(index)

                ctx.set(dut.ack, 1 << index)
                await ctx.tick()
                ctx.set(dut.ack, 0)

            self.assertEqual(order, list(range(8)) * 2)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_starvation_bound(self):
        event_map, sources = self._make(["rise"] * 8)
        dut = event.Arbiter(event_map)

        async def testbench(ctx):
            async def pulse(source):
                ctx.set(source.i, 1)
                await ctx.tick()
                await ctx.tick()
                ctx.set(source.i, 0)
                await ctx.tick()

            ctx.set(dut.enable, 0xFF)
            # Source 7 raises a single edge before any other source and stays latched.
            await pulse(sources[7])

            first_served = None
            for round_index in range(8):
                for index in range(7):
                    await pulse(sources[index])

                ctx.set(dut.claim_stb, 1)
                await ctx.tick()
                ctx.set(dut.claim_stb, 0)
                granted = ctx.get(dut.claim_index)

                ctx.set(dut.ack, 1 << granted)
                await ctx.tick()
                ctx.set(dut.ack, 0)

                if granted == 7 and first_served is None:
                    first_served = round_index + 1

            self.assertIsNotNone(first_served)
            self.assertLessEqual(first_served, 8)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_held_item_stable(self):
        event_map, sources = self._make(["level"] * 4)
        dut = event.Arbiter(event_map)

        async def testbench(ctx):
            ctx.set(dut.enable, 0xF)
            for source in sources:
                ctx.set(source.i, 1)
            await ctx.tick()

            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            ctx.set(dut.claim_stb, 0)
            held = ctx.get(dut.claim_index)
            self.assertEqual(ctx.get(dut.in_service), 1 << held)

            # Masking every source while the item is held must not replace it.
            ctx.set(dut.enable, 0x0)
            for _ in range(5):
                await ctx.tick()
                self.assertEqual(ctx.get(dut.claim_valid), 1)
                self.assertEqual(ctx.get(dut.claim_index), held)
                self.assertEqual(ctx.get(dut.in_service), 1 << held)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_no_eligible_source(self):
        event_map, sources = self._make(["level"] * 4)
        dut = event.Arbiter(event_map)

        async def testbench(ctx):
            ctx.set(dut.enable, 0xF)
            await ctx.tick()
            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            ctx.set(dut.claim_stb, 0)
            self.assertEqual(ctx.get(dut.claim_valid), 0)
            self.assertEqual(ctx.get(dut.irq), 0)

            # Active but masked sources are not claimable.
            for source in sources:
                ctx.set(source.i, 1)
            ctx.set(dut.enable, 0x0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.irq), 0)
            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            ctx.set(dut.claim_stb, 0)
            self.assertEqual(ctx.get(dut.claim_valid), 0)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_edge_latched_and_re_edge(self):
        event_map, sources = self._make(["rise"])
        dut = event.Arbiter(event_map)

        async def testbench(ctx):
            async def pulse(source):
                ctx.set(source.i, 1)
                await ctx.tick()
                await ctx.tick()
                ctx.set(source.i, 0)
                await ctx.tick()

            ctx.set(dut.enable, 0x1)
            await pulse(sources[0])
            self.assertEqual(ctx.get(dut.pending), 0b1)

            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            ctx.set(dut.claim_stb, 0)
            self.assertEqual(ctx.get(dut.claim_index), 0)
            # Claiming consumes the latched edge.
            self.assertEqual(ctx.get(dut.pending), 0b0)

            # A new edge while the source is in service is latched independently.
            await pulse(sources[0])
            self.assertEqual(ctx.get(dut.pending), 0b1)

            ctx.set(dut.ack, 0b1)
            await ctx.tick()
            ctx.set(dut.ack, 0)
            self.assertEqual(ctx.get(dut.claim_valid), 0)
            self.assertEqual(ctx.get(dut.in_service), 0b0)
            # Acknowledgement must not erase the edge that arrived during service.
            self.assertEqual(ctx.get(dut.pending), 0b1)

            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            ctx.set(dut.claim_stb, 0)
            self.assertEqual(ctx.get(dut.claim_index), 0)
            ctx.set(dut.ack, 0b1)
            await ctx.tick()
            ctx.set(dut.ack, 0)
            self.assertEqual(ctx.get(dut.pending), 0b0)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_ack_does_not_clear_others(self):
        event_map, sources = self._make(["rise"] * 4)
        dut = event.Arbiter(event_map)

        async def testbench(ctx):
            async def pulse(source):
                ctx.set(source.i, 1)
                await ctx.tick()
                await ctx.tick()
                ctx.set(source.i, 0)
                await ctx.tick()

            ctx.set(dut.enable, 0xF)
            await pulse(sources[1])
            await pulse(sources[3])
            self.assertEqual(ctx.get(dut.pending), 0b1010)

            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            ctx.set(dut.claim_stb, 0)
            self.assertEqual(ctx.get(dut.claim_index), 1)
            # Source 3 stays pending while source 1 is consumed by its claim.
            self.assertEqual(ctx.get(dut.pending), 0b1000)

            ctx.set(dut.ack, 1 << 1)
            await ctx.tick()
            ctx.set(dut.ack, 0)
            self.assertEqual(ctx.get(dut.pending), 0b1000)

            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            ctx.set(dut.claim_stb, 0)
            self.assertEqual(ctx.get(dut.claim_index), 3)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_mixed_level_and_edge(self):
        level_source = event.Source(trigger="level", path=("level",))
        edge_source  = event.Source(trigger="rise", path=("edge",))
        event_map = event.EventMap()
        event_map.add(level_source)
        event_map.add(edge_source)
        dut = event.Arbiter(event_map)

        async def testbench(ctx):
            ctx.set(dut.enable, 0b11)
            ctx.set(level_source.i, 1)
            await ctx.tick()

            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            ctx.set(dut.claim_stb, 0)
            self.assertEqual(ctx.get(dut.claim_index), 0)

            # While the level source is held, an edge on the other source latches.
            ctx.set(edge_source.i, 1)
            await ctx.tick()
            await ctx.tick()
            ctx.set(edge_source.i, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.pending), 0b10)

            # Dropping the held level line does not change the published claim.
            ctx.set(level_source.i, 0)
            self.assertEqual(ctx.get(dut.claim_valid), 1)
            self.assertEqual(ctx.get(dut.claim_index), 0)

            ctx.set(dut.ack, 0b01)
            await ctx.tick()
            ctx.set(dut.ack, 0)
            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            ctx.set(dut.claim_stb, 0)
            self.assertEqual(ctx.get(dut.claim_index), 1)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_level_re_requests_after_ack(self):
        event_map, sources = self._make(["level"])
        dut = event.Arbiter(event_map)

        async def testbench(ctx):
            ctx.set(dut.enable, 0x1)
            ctx.set(sources[0].i, 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.irq), 1)

            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            ctx.set(dut.claim_stb, 0)
            # While held, the still-asserted level cannot be claimed again.
            self.assertEqual(ctx.get(dut.irq), 0)

            ctx.set(dut.ack, 0x1)
            await ctx.tick()
            ctx.set(dut.ack, 0)
            # The persistent condition becomes a fresh request after acknowledgement.
            self.assertEqual(ctx.get(dut.irq), 1)

            ctx.set(dut.claim_stb, 1)
            await ctx.tick()
            ctx.set(dut.claim_stb, 0)
            self.assertEqual(ctx.get(dut.claim_valid), 1)
            self.assertEqual(ctx.get(dut.claim_index), 0)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()
