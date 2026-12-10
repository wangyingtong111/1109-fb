import unittest

from migen import run_simulation

from litespi.core.mmap import LiteSPIMMAP
from litespi.common import MMAP_READ_TIMEOUT
from litespi.opcodes import SpiNorFlashOpCodes as Codes
from litespi.spi_nor_flash_module import SpiNorFlashModule
from litespi.ids import SpiNorFlashManufacturerIDs


class _TimeoutChip(SpiNorFlashModule):
    manufacturer_id = SpiNorFlashManufacturerIDs.NONJEDEC
    device_id = 0x7697
    name = "timeout-chip"

    total_size = 2097152
    page_size = 256
    total_pages = 8192

    supported_opcodes = [Codes.READ_1_1_1, Codes.PP_1_1_1]
    dummy_bits = 0


OLD_DATA = 0x11223344
NEW_DATA = 0x55667788
SAME_DATA = 0x12345678


def run_ownership_case(mode, old_data=OLD_DATA, new_data=NEW_DATA,
                       timeout_cycles=8, old_delay=20, cancel_hold=3):
    timeout = timeout_cycles if mode == "timeout" else MMAP_READ_TIMEOUT
    dut = LiteSPIMMAP(
        flash=_TimeoutChip(Codes.READ_1_1_1, []),
        with_csr=False,
        read_timeout=timeout,
    )
    log = {
        "tx": [],
        "rx": [],
        "samples": [],
        "first": None,
        "second": None,
        "cancel_event": None,
    }

    def wishbone():
        yield dut.bus.adr.eq(0x10)
        yield dut.bus.we.eq(0)
        yield dut.bus.sel.eq(0xF)
        yield dut.bus.cyc.eq(1)
        yield dut.bus.stb.eq(1)
        yield

        if mode == "timeout":
            for poll in range(128):
                if (yield dut.bus.err):
                    log["first"] = {
                        "kind": "timeout",
                        "poll": poll,
                        "err": 1,
                        "ack": (yield dut.bus.ack),
                        "state": (yield dut.fsm.state),
                        "event": (yield dut.read_timeout_event),
                    }
                    break
                if (yield dut.bus.ack):
                    log["first"] = {
                        "kind": "ack",
                        "poll": poll,
                        "err": (yield dut.bus.err),
                        "ack": 1,
                        "state": (yield dut.fsm.state),
                    }
                    break
                yield
        else:
            for _ in range(128):
                if (yield dut.fsm.state) == dut.fsm.encoding["BURST-DAT"]:
                    break
                yield
            for _ in range(cancel_hold):
                yield
            log["first"] = {
                "kind": "cancel",
                "err": (yield dut.bus.err),
                "ack": (yield dut.bus.ack),
                "state": (yield dut.fsm.state),
            }

        yield dut.bus.cyc.eq(0)
        yield dut.bus.stb.eq(0)
        yield
        if mode == "cancel":
            log["cancel_event"] = yield dut.read_cancel_event

        yield dut.bus.adr.eq(0x20)
        yield dut.bus.cyc.eq(1)
        yield dut.bus.stb.eq(1)
        yield

        for poll in range(256):
            if (yield dut.bus.ack):
                log["second"] = {
                    "poll": poll,
                    "data": (yield dut.bus.dat_r),
                    "state": (yield dut.fsm.state),
                }
                break
            if (yield dut.bus.err):
                log["second"] = {
                    "error": True,
                    "poll": poll,
                    "state": (yield dut.fsm.state),
                }
                break
            yield

        yield dut.bus.cyc.eq(0)
        yield dut.bus.stb.eq(0)

    def phy():
        yield dut.sink.valid.eq(0)
        yield dut.source.ready.eq(1)
        pending = []
        active = None
        tx_count = 0

        for cycle in range(320):
            source_valid = yield dut.source.valid
            source_ready = yield dut.source.ready
            if source_valid and source_ready:
                tx_count += 1
                source_data = yield dut.source.data
                source_len = yield dut.source.len
                source_mask = yield dut.source.mask
                fsm_state = yield dut.fsm.state
                log["tx"].append((
                    cycle,
                    tx_count,
                    source_data,
                    source_len,
                    source_mask,
                    fsm_state,
                ))

                if tx_count == 3:
                    pending.append((cycle + old_delay, old_data, True))
                    yield dut.source.ready.eq(0)
                elif tx_count == 6:
                    pending.append((cycle + 2, new_data, False))
                else:
                    pending.append((cycle + 2, 0, False))

            if active is not None:
                if (yield dut.sink.ready):
                    discard = yield dut.response_filter.discard
                    fsm_state = yield dut.fsm.state
                    log["rx"].append((
                        cycle,
                        active[1],
                        active[2],
                        discard,
                        fsm_state,
                    ))
                    yield dut.sink.valid.eq(0)
                    if active[2]:
                        yield dut.source.ready.eq(1)
                    active = None
            else:
                due = [item for item in pending if item[0] <= cycle]
                if due:
                    item = min(due, key=lambda entry: entry[0])
                    pending.remove(item)
                    active = item
                    yield dut.sink.data.eq(item[1])
                    yield dut.sink.valid.eq(1)

            yield

    def monitor():
        for _ in range(180):
            timer_done = yield dut.read_timeout_timer.done
            bus_err = yield dut.bus.err
            fsm_state = yield dut.fsm.state
            discard = yield dut.response_filter.discard
            timeout_event = yield dut.read_timeout_event
            cancel_event = yield dut.read_cancel_event
            log["samples"].append((
                timer_done,
                bus_err,
                fsm_state,
                discard,
                timeout_event,
                cancel_event,
            ))
            yield

    run_simulation(dut, [wishbone(), phy(), monitor()])
    return dut, log


class TestMMAPReadTimeoutOwnership(unittest.TestCase):
    def test_invalid_timeout_rejected(self):
        with self.assertRaises(ValueError):
            LiteSPIMMAP(
                flash=_TimeoutChip(Codes.READ_1_1_1, []),
                with_csr=False,
                read_timeout=0,
            )

    def test_timeout_is_visible_within_two_cycles(self):
        dut = LiteSPIMMAP(
            flash=_TimeoutChip(Codes.READ_1_1_1, []),
            with_csr=False,
            read_timeout=16,
        )
        samples = []

        def monitor():
            for _ in range(120):
                timer_done = yield dut.read_timeout_timer.done
                bus_err = yield dut.bus.err
                fsm_state = yield dut.fsm.state
                samples.append((
                    timer_done,
                    bus_err,
                    fsm_state,
                ))
                yield

        def wishbone():
            yield dut.bus.adr.eq(0x10)
            yield dut.bus.cyc.eq(1)
            yield dut.bus.stb.eq(1)
            yield
            for _ in range(100):
                if (yield dut.bus.err):
                    break
                yield
            yield dut.bus.cyc.eq(0)
            yield dut.bus.stb.eq(0)

        def phy():
            yield dut.sink.valid.eq(0)
            yield dut.source.ready.eq(1)
            phase = 0
            for _ in range(160):
                if (yield dut.source.valid):
                    phase += 1
                    yield
                    if phase in (1, 2):
                        yield dut.sink.data.eq(0)
                        yield dut.sink.valid.eq(1)
                        yield
                        yield dut.sink.valid.eq(0)
                yield

        run_simulation(dut, [wishbone(), phy(), monitor()])

        done_index = next(i for i, sample in enumerate(samples) if sample[0])
        err_index = next(i for i, sample in enumerate(samples) if sample[1])
        self.assertGreaterEqual(err_index, done_index)
        self.assertLessEqual(err_index - done_index, 2)
        self.assertEqual(dut.fsm.encoding["READ-TIMEOUT"], samples[err_index][2])

    def test_timeout_discards_late_word_before_new_read(self):
        dut, log = run_ownership_case("timeout")

        self.assertEqual(log["first"]["kind"], "timeout")
        self.assertEqual(log["first"]["err"], 1)
        self.assertEqual(log["first"]["ack"], 0)
        self.assertEqual(log["first"]["state"], dut.fsm.encoding["READ-TIMEOUT"])
        self.assertTrue(any(sample[4] for sample in log["samples"]))

        stale_rx = [entry for entry in log["rx"] if entry[2]]
        self.assertEqual(len(stale_rx), 1)
        self.assertEqual(stale_rx[0][1], OLD_DATA)
        self.assertEqual(stale_rx[0][3], 1)
        self.assertEqual(stale_rx[0][4], dut.fsm.encoding["BURST-CMD"])

        self.assertEqual([entry[1] for entry in log["tx"]], [1, 2, 3, 4, 5, 6])
        self.assertEqual(
            [entry[2] for entry in log["tx"]],
            [Codes.READ_1_1_1.code, 0x10 << 2, 0,
             Codes.READ_1_1_1.code, 0x20 << 2, 0],
        )
        self.assertLess(stale_rx[0][0], log["tx"][3][0])

        final_rx = [entry for entry in log["rx"] if not entry[2]][-1]
        self.assertEqual(final_rx[1], NEW_DATA)
        self.assertEqual(final_rx[3], 0)
        self.assertIsNotNone(log["second"])
        self.assertNotIn("error", log["second"])
        self.assertEqual(log["second"]["data"], NEW_DATA)
        self.assertEqual(log["second"]["state"], dut.fsm.encoding["BURST-DAT"])
        self.assertEqual(len(dut.response_filter.discard), 1)

    def test_cancel_then_same_value_late_word_is_not_new_result(self):
        dut, log = run_ownership_case(
            "cancel",
            old_data=SAME_DATA,
            new_data=SAME_DATA,
        )

        self.assertEqual(log["first"]["kind"], "cancel")
        self.assertEqual(log["first"]["err"], 0)
        self.assertEqual(log["first"]["ack"], 0)
        self.assertTrue(any(sample[5] for sample in log["samples"]))
        self.assertEqual(max(sample[5] for sample in log["samples"]), 1)

        stale_rx = [entry for entry in log["rx"] if entry[2]]
        self.assertEqual(len(stale_rx), 1)
        self.assertEqual(stale_rx[0][1], SAME_DATA)
        self.assertEqual(stale_rx[0][3], 1)

        self.assertEqual([entry[2] for entry in log["tx"]], [
            Codes.READ_1_1_1.code, 0x10 << 2, 0,
            Codes.READ_1_1_1.code, 0x20 << 2, 0,
        ])
        self.assertEqual(log["second"]["data"], SAME_DATA)
        self.assertEqual(log["second"]["state"], dut.fsm.encoding["BURST-DAT"])
        self.assertEqual(len(dut.response_filter.discard), 1)

    def test_consecutive_reads_still_share_burst(self):
        dut = LiteSPIMMAP(
            flash=_TimeoutChip(Codes.READ_1_1_1, []),
            with_csr=False,
        )
        values = []
        transfers = []

        def wishbone():
            values.append((yield from dut.bus.read(0x10)))
            values.append((yield from dut.bus.read(0x11)))

        def phy():
            yield dut.sink.valid.eq(0)
            yield dut.source.ready.eq(1)
            for _ in range(256):
                if (yield dut.source.valid):
                    transfer = {
                        "data": (yield dut.source.data),
                        "len": (yield dut.source.len),
                        "width": (yield dut.source.width),
                        "mask": (yield dut.source.mask),
                    }
                    transfers.append(transfer)
                    yield
                    if transfer["len"] == 32 and transfer["mask"] == 0:
                        yield dut.sink.data.eq(NEW_DATA)
                    yield dut.sink.valid.eq(1)
                    yield
                    yield dut.sink.valid.eq(0)
                    if len(transfers) == 4:
                        break
                else:
                    yield

        run_simulation(dut, [wishbone(), phy()])

        self.assertEqual(values, [NEW_DATA, NEW_DATA])
        self.assertEqual([transfer["data"] for transfer in transfers], [
            Codes.READ_1_1_1.code,
            0x10 << 2,
            0,
            0,
        ])
        self.assertEqual([transfer["len"] for transfer in transfers], [8, 24, 32, 32])


if __name__ == "__main__":
    unittest.main()
