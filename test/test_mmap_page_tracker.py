import unittest

from migen import *
from migen.sim import run_simulation

from litespi import LiteSPI
from litespi.flash_model import LiteSPINORFlashModel
from litespi.ids import SpiNorFlashManufacturerIDs
from litespi.opcodes import SpiNorFlashOpCodes as Codes
from litespi.phy.generic import LiteSPIPHY
from litespi.spi_nor_flash_module import SpiNorFlashModule
from litespi.core.mmap import LiteSPIMMAP
from litespi.core.mmap_write_tracker import MMAPWritePageTracker


class _NonPowerPageFlash(SpiNorFlashModule):
    manufacturer_id = SpiNorFlashManufacturerIDs.NONJEDEC
    device_id       = 0x2400
    name            = "non-power-page"

    total_size  = 540672
    page_size   = 264
    total_pages = 2048

    supported_opcodes = [Codes.READ_1_1_1, Codes.PP_1_1_1]
    dummy_bits = 8


class _TrackingFlash(SpiNorFlashModule):
    manufacturer_id = SpiNorFlashManufacturerIDs.NONJEDEC
    device_id       = 0x1234
    name            = "page-tracking"

    total_size  = 512
    page_size   = 256
    total_pages = 2

    supported_opcodes = [Codes.READ_1_1_1, Codes.PP_1_1_1]
    dummy_bits = 8


class _TrackingDUT(Module):
    def __init__(self, init):
        self.flash = flash = _TrackingFlash(Codes.READ_1_1_1, program_cmd=Codes.PP_1_1_1)
        self.pads = pads = Record([
            ("clk", 1),
            ("cs_n", 1),
            ("mosi", 1),
            ("miso", 1),
        ])
        self.submodules.phy = LiteSPIPHY(
            pads            = pads,
            flash           = flash,
            device          = "sim",
            default_divisor = 4,
            cs_delay        = 0,
        )
        self.submodules.spi = LiteSPI(
            phy             = self.phy,
            with_master     = False,
            with_csr        = False,
            with_mmap_write = "csr",
        )
        self.submodules.flash_model = LiteSPINORFlashModel(
            pads           = pads,
            flash          = flash,
            init           = init,
            with_program   = True,
            program_cycles = 4,
        )


class TestMMAPWritePageTracker(unittest.TestCase):
    def test_state_counts_and_records_are_coherent(self):
        dut = MMAPWritePageTracker(page_size=256, total_pages=4, record_depth=8)
        observations = []

        def pulse(signal):
            yield signal.eq(1)
            yield
            yield signal.eq(0)
            yield

        def generator():
            observations.append((
                "reset",
                (yield dut.state),
                (yield dut.sequence),
                (yield dut.completed),
                (yield dut.event_occupancy),
                (yield dut.event_empty),
            ))

            # Page 0, byte address 0: one byte whose value is zero.
            yield dut.start_address.eq(0)
            yield from pulse(dut.start)
            yield dut.byte_data.eq(0x00)
            yield from pulse(dut.byte_tick)
            yield from pulse(dut.complete)
            observations.append((
                "zero",
                (yield dut.state),
                (yield dut.sequence),
                (yield dut.completed),
                (yield dut.active_sequence),
                (yield dut.active_page),
                (yield dut.active_offset),
                (yield dut.active_length),
                (yield dut.active_first),
                (yield dut.event_occupancy),
                (yield dut.event.sequence),
                (yield dut.event.page),
                (yield dut.event.offset),
                (yield dut.event.length),
                (yield dut.event.first_data),
            ))

            # The same page and identical payload are a separate transaction.
            yield dut.start_address.eq(0)
            yield from pulse(dut.start)
            yield dut.byte_data.eq(0x00)
            yield from pulse(dut.byte_tick)
            yield from pulse(dut.complete)
            observations.append((
                "identical",
                (yield dut.state),
                (yield dut.sequence),
                (yield dut.completed),
                (yield dut.event_occupancy),
                (yield dut.event.sequence),
            ))

            # Pop the oldest record; the second identical record becomes the head.
            yield dut.pop.eq(1)
            yield
            yield dut.pop.eq(0)
            yield
            observations.append((
                "popped",
                (yield dut.event_occupancy),
                (yield dut.event_empty),
                (yield dut.event.sequence),
            ))

        run_simulation(dut, [generator()])
        self.assertEqual(observations[0], ("reset", 0, 0, 0, 0, 1))
        self.assertEqual(observations[1][0], "zero")
        self.assertEqual(observations[1][1:10], (2, 1, 1, 0, 0, 0, 1, 0, 1))
        self.assertEqual(observations[1][10:], (0, 0, 0, 1, 0))
        self.assertEqual(observations[2], ("identical", 2, 2, 2, 2, 0))
        self.assertEqual(observations[3], ("popped", 1, 0, 1))

    def test_slow_reader_overflow_is_deterministic_and_does_not_block_counts(self):
        dut = MMAPWritePageTracker(page_size=256, total_pages=4, record_depth=4)
        result = {}

        def pulse(signal):
            yield signal.eq(1)
            yield
            yield signal.eq(0)
            yield

        def generator():
            for index in range(6):
                yield dut.start_address.eq(index * 256)
                yield from pulse(dut.start)
                yield dut.byte_data.eq(index)
                yield from pulse(dut.byte_tick)
                yield from pulse(dut.complete)
            yield
            result.update(
                state=(yield dut.state),
                started=(yield dut.sequence),
                completed=(yield dut.completed),
                occupancy=(yield dut.event_occupancy),
                full=(yield dut.event_full),
                overflow=(yield dut.overflow),
                dropped=(yield dut.dropped),
            )

        run_simulation(dut, [generator()])
        self.assertEqual(result, {
            "state": 2,
            "started": 6,
            "completed": 6,
            "occupancy": 4,
            "full": 1,
            "overflow": 1,
            "dropped": 2,
        })

    def test_pending_and_done_states_are_readable_within_two_cycles(self):
        dut = MMAPWritePageTracker(page_size=256, total_pages=4, record_depth=4)
        trace = []

        def generator():
            yield dut.start_address.eq(0)
            yield dut.start.eq(1)
            for cycle in range(2):
                yield
                trace.append(("start", cycle, (yield dut.state)))
            yield dut.start.eq(0)
            yield

            yield dut.complete.eq(1)
            for cycle in range(2):
                yield
                trace.append(("complete", cycle, (yield dut.state), (yield dut.completed)))
            yield dut.complete.eq(0)
            yield

        run_simulation(dut, [generator()])
        start_states    = [entry[2] for entry in trace if entry[0] == "start"]
        complete_states = [(entry[2], entry[3]) for entry in trace if entry[0] == "complete"]
        self.assertEqual(start_states[-1], MMAPWritePageTracker.STATE_PENDING)
        self.assertIn(MMAPWritePageTracker.STATE_PENDING, start_states)
        self.assertEqual(complete_states[-1], (MMAPWritePageTracker.STATE_DONE, 1))
        self.assertIn((MMAPWritePageTracker.STATE_DONE, 1), complete_states)

    def test_non_power_of_two_page_geometry_records_raw_address(self):
        dut    = MMAPWritePageTracker(page_size=264, total_pages=2048, record_depth=2)
        result = {}

        def pulse(signal):
            yield signal.eq(1)
            yield
            yield signal.eq(0)
            yield

        def generator():
            yield dut.start_address.eq(264)
            yield from pulse(dut.start)
            yield from pulse(dut.complete)
            result["address"] = (yield dut.event.address)
            result["page"]    = (yield dut.event.page)
            result["state"]   = (yield dut.state)

        run_simulation(dut, [generator()])
        self.assertEqual(result, {
            "address": 264,
            "page":    0,
            "state":   MMAPWritePageTracker.STATE_DONE,
        })

    def test_non_power_of_two_page_mmap_constructs(self):
        mmap = LiteSPIMMAP(
            flash      = _NonPowerPageFlash(Codes.READ_1_1_1, program_cmd=Codes.PP_1_1_1),
            with_write = "csr",
        )
        self.assertIsNotNone(mmap.write_tracker)

    def test_mmap_observation_overflow_does_not_drop_main_writes(self):
        from test.test_spi_mmap import TestSPIMMAP

        dut       = LiteSPIMMAP(
            flash      = TestSPIMMAP.DummyChip(Codes.READ_1_1_1, [], program_cmd=Codes.PP_1_1_1),
            with_write = "csr",
            endianness = "little",
        )
        tracker   = dut.write_tracker
        transfers = []
        result    = {}
        write_count = 20

        def phy_responder():
            yield "passive"
            yield dut.sink.valid.eq(0)
            yield dut.source.ready.eq(1)
            while True:
                if (yield dut.source.valid):
                    transfers.append((yield dut.source.data))
                    yield
                    yield dut.sink.valid.eq(1)
                    yield
                    yield dut.sink.valid.eq(0)
                yield

        def bus_generator():
            yield dut.write_config.fields.write_enable.eq(1)
            yield
            for index in range(write_count):
                address = 0x100 + index * 64
                yield from dut.bus.write(address, 0x1000 + index)
            for _ in range(400):
                yield
            result.update(
                started   = (yield tracker.sequence),
                completed = (yield tracker.completed),
                occupancy = (yield tracker.event_occupancy),
                full      = (yield tracker.event_full),
                overflow  = (yield tracker.overflow),
                dropped   = (yield tracker.dropped),
                pp_count  = transfers.count(Codes.PP_1_1_1.code),
            )

        run_simulation(dut, [bus_generator(), phy_responder()])
        self.assertEqual(result, {
            "started":   write_count,
            "completed": write_count,
            "occupancy": tracker.record_depth,
            "full":      1,
            "overflow":  1,
            "dropped":   write_count - tracker.record_depth,
            "pp_count":  write_count,
        })

    def test_integrated_cross_page_mask_and_coherent_records(self):
        init = [0xFF] * 512
        init[255] = 0xA5
        dut   = _TrackingDUT(init)
        mmap  = dut.spi.mmap
        tracker = mmap.write_tracker
        reads = []
        records = []
        records_holder = {}

        writes = [
            (62, 0x11223344, 0xF),
            (63, 0x33445566, 0b1110),
            (64, 0x778899AA, 0xF),
            (65, 0xBBCCDDEE, 0xF),
            (10, 0x00000000, 0xF),
        ]
        expected_reads = [
            (62, 0x11223344),
            (63, 0x334455A5),
            (64, 0x778899AA),
            (65, 0xBBCCDDEE),
            (10, 0x00000000),
        ]

        def generator():
            yield mmap.write_config.fields.write_enable.eq(1)
            yield
            for address, data, sel in writes:
                yield from mmap.bus.write(address, data, sel=sel)
            yield mmap.write_config.fields.write_enable.eq(0)
            yield

            for address, _ in expected_reads:
                reads.append((address, (yield from mmap.bus.read(address))))

            snapshot = {
                "state":       (yield mmap.write_status.fields.state),
                "pending":     (yield mmap.write_status.fields.pending),
                "started":     (yield mmap.write_counts.fields.started),
                "completed":   (yield mmap.write_counts.fields.completed),
                "occupancy":   (yield mmap.write_status.fields.event_occupancy),
                "empty":       (yield mmap.write_status.fields.event_empty),
                "overflow":    (yield mmap.write_status.fields.overflow),
                "dropped":     (yield mmap.write_event_status.fields.dropped),
                "last_seq":    (yield mmap.write_event_status.fields.last_sequence),
            }
            records_holder["snapshot"] = snapshot

            records_holder["head_csr"] = (
                (yield mmap.write_event_data.fields.sequence),
                (yield mmap.write_event_data.fields.address),
                (yield mmap.write_event_data.fields.page),
                (yield mmap.write_event_data.fields.offset),
                (yield mmap.write_event_data.fields.length),
                (yield mmap.write_event_data.fields.first_data),
            )

            for _ in range(3):
                records.append((
                    (yield tracker.event.sequence),
                    (yield tracker.event.page),
                    (yield tracker.event.offset),
                    (yield tracker.event.length),
                    (yield tracker.event.first_data),
                ))
                yield mmap.write_event_ctrl.fields.pop.eq(1)
                yield
                yield mmap.write_event_ctrl.fields.pop.eq(0)
                yield

        run_simulation(dut, [generator()])

        self.assertEqual(reads, expected_reads)
        self.assertEqual(records_holder["snapshot"], {
            "state":     MMAPWritePageTracker.STATE_DONE,
            "pending":   0,
            "started":   3,
            "completed": 3,
            "occupancy": 3,
            "empty":     0,
            "overflow":  0,
            "dropped":  0,
            "last_seq":  2,
        })
        self.assertEqual(records_holder["head_csr"], (0, 248, 0, 248, 7, 0x11))
        self.assertEqual(records, [
            (0, 0, 248, 7, 0x11),
            (1, 1, 0,   8, 0x77),
            (2, 0, 40,  4, 0x00),
        ])


if __name__ == "__main__":
    unittest.main()
