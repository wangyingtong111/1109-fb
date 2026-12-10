#
# This file is part of LiteI2C
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

# The pinned Migen snapshot's MemoryToArray transform does not handle the write-only memory
# ports used by depth > 1 stream FIFOs. Simulation only: provide the read-data signal.
import migen.fhdl.specials as _migen_specials
_orig_memory_get_port = _migen_specials.Memory.get_port


def _memory_get_port_with_read(self, *args, **kwargs):
    kwargs["read_capable"] = True
    return _orig_memory_get_port(self, *args, **kwargs)


_migen_specials.Memory.get_port = _memory_get_port_with_read

from litei2c import LiteI2C
from litei2c.core.master import LiteI2CMaster
from litei2c.common import I2CStage, I2CResultError

from i2c_target import I2CPads, I2CTarget


RESULT_FIELDS = [
    "stage", "error", "tx_acked", "rx_count", "addr", "seq",
    "nack", "bus_error", "tx_unfinished", "rx_unfinished", "valid",
]


def result_queue_driver(master, records, events):
    """Fill a four-entry result FIFO, check full back-pressure and pop in order."""
    for record in records[:4]:
        for name, value in record.items():
            yield getattr(master.sink, name).eq(value)
        yield master.sink.valid.eq(1)
        for _ in range(10000):
            yield
            if (yield master.sink.ready):
                break
        else:
            events.append(("timeout", "fill"))
            return
        yield master.sink.valid.eq(0)
        yield

    initial = {}
    for name in RESULT_FIELDS:
        initial[name] = (yield getattr(master._result.fields, name))
    events.append(("initial", initial))

    hold = []
    for _ in range(8):
        hold.append(((yield master._result.fields.seq),
                     (yield master._result.fields.stage)))
        yield
    events.append(("hold", hold))

    fifth = records[4]
    for name, value in fifth.items():
        yield getattr(master.sink, name).eq(value)
    yield master.sink.valid.eq(1)
    for _ in range(3):
        events.append(("full", (yield master.sink.ready), (yield master.rx_fifo.level)))
        yield

    # Back-pressure is observed while the fifth beat waits. Remove it, pop the oldest
    # record, then perform a normal handshake for the fifth beat into the free slot.
    yield master.sink.valid.eq(0)
    yield
    yield master._rxtx.rd_stb.eq(1)
    yield
    yield master._rxtx.rd_stb.eq(0)
    yield
    for _ in range(100):
        yield
        if (yield master._result.fields.seq) == 2:
            break
    else:
        events.append(("timeout", "pop-oldest"))
        return

    for name, value in fifth.items():
        yield getattr(master.sink, name).eq(value)
    yield master.sink.valid.eq(1)
    for _ in range(100):
        yield
        if (yield master.sink.ready):
            break
    else:
        events.append(("timeout", "fifth-fill"))
        return
    yield master.sink.valid.eq(0)
    yield

    for _ in range(4):
        for _ in range(2):
            yield
        head = {}
        for name in RESULT_FIELDS:
            head[name] = (yield getattr(master._result.fields, name))
        events.append(("head", head))
        yield master._rxtx.rd_stb.eq(1)
        yield
        yield master._rxtx.rd_stb.eq(0)
        yield

    yield
    events.append(("empty", (yield master._result.fields.valid),
                    (yield master.rx_fifo.level)))


def master_sequence_driver(master, elements, observations):
    """Queue four register requests, retain all results, then read them in order."""
    status = master._status.fields
    result = master._result.fields

    yield master._active.storage.eq(1)
    yield

    for element in elements:
        for name in ["len_tx", "len_rx", "recover"]:
            yield getattr(master._settings.fields, name).eq(element.get(name, 0))
        yield master._addr.storage.eq(element["addr"])

        for _ in range(100000):
            if (yield status.tx_ready):
                break
            yield
        else:
            observations.append(("timeout", "tx_ready"))
            return

        yield master._rxtx.wr_data.eq(element.get("data", 0))
        yield master._rxtx.wr_stb.eq(1)
        yield
        yield master._rxtx.wr_stb.eq(0)
        yield

    for _ in range(200000):
        if (yield master.rx_fifo.level) == len(elements):
            break
        yield
    else:
        observations.append(("timeout", "rx_level=%d" % (yield master.rx_fifo.level)))
        return

    hold = []
    for _ in range(8):
        hold.append(((yield result.seq), (yield result.stage)))
        yield
    observations.append(("hold", hold))

    for _ in elements:
        for _ in range(2):
            yield
        record = {}
        for name in RESULT_FIELDS:
            record[name] = (yield getattr(result, name))
        record["data"] = (yield master._rxtx.rd_data)
        observations.append(("record", record))
        yield master._rxtx.rd_stb.eq(1)
        yield
        yield master._rxtx.rd_stb.eq(0)
        yield

    yield master._active.storage.eq(0)
    for _ in range(256):
        yield


class TestResultReportQueue(unittest.TestCase):
    def test_four_entry_queue_keeps_records_and_backpressures(self):
        master   = LiteI2CMaster(tx_fifo_depth=1, rx_fifo_depth=4)
        records  = []
        for sequence in range(1, 6):
            records.append(dict(
                data=0, nack=sequence == 2, bus_error=sequence == 5,
                unfinished_tx=0, unfinished_rx=0,
                stage=sequence, error=sequence % 8, addr=0x40 + sequence,
                seq=sequence, tx_acked=sequence % 4, rx_count=(sequence + 1) % 4,
            ))
        events = []
        run_simulation(master, [result_queue_driver(master, records, events)])
        self.assertFalse([event for event in events if event[0] == "timeout"], events)

        initial = next(event[1] for event in events if event[0] == "initial")
        self.assertEqual(initial["seq"], 1)
        self.assertEqual(initial["addr"], 0x41)
        self.assertEqual(initial["stage"], 1)
        self.assertTrue(all(seq == 1 and stage == 1 for seq, stage in
                           next(event[1] for event in events if event[0] == "hold")))

        full_events = [event for event in events if event[0] == "full"]
        full_samples = [(ready, level) for _, ready, level in full_events]
        self.assertTrue(all(ready == 0 and level == 4 for ready, level in full_samples))

        heads = [event[1] for event in events if event[0] == "head"]
        self.assertEqual([record["seq"] for record in heads], [2, 3, 4, 5])
        self.assertEqual([record["addr"] for record in heads], [0x42, 0x43, 0x44, 0x45])
        self.assertEqual([record["tx_acked"] for record in heads], [2, 3, 0, 1])

        empty = next(event[1:] for event in events if event[0] == "empty")
        self.assertEqual(empty, (0, 0))


class TestI2CResultReport(unittest.TestCase):
    sys_clk_freq = 4e6  # 10 sys clock cycles per quarter SCL period at 100 kHz.

    def test_address_data_and_pin_failures_have_stage_and_byte_range(self):
        pads = I2CPads()
        dut  = LiteI2C(
            self.sys_clk_freq,
            pads=pads,
            i2c_master_tx_fifo_depth=4,
            i2c_master_rx_fifo_depth=4,
        )
        target = I2CTarget(pads, write_nack_after=1, stuck_after_writes=4)
        elements = [
            dict(addr=0x51, data=0,          len_tx=0, len_rx=0),
            dict(addr=0x50, data=0x0102,      len_tx=2, len_rx=0),
            dict(addr=0x50, data=0x55,        len_tx=1, len_rx=0),
            dict(addr=0x50, data=0xaa,        len_tx=1, len_rx=0),
        ]
        observations = []
        run_simulation(dut, [
            master_sequence_driver(dut.master, elements, observations),
            target.generator(),
        ])

        self.assertFalse([item for item in observations if item[0] == "timeout"],
                         observations)
        self.assertEqual(target.event_names(), [
            "START", "ADDR 0x51 W", "STOP",
            "START", "ADDR 0x50 W", "WR 0x01", "WR 0x02", "STOP",
            "START", "ADDR 0x50 W", "WR 0x55", "STOP",
            # The final pin stays low after the last byte ACK, so no STOP edge is visible.
            "START", "ADDR 0x50 W", "WR 0xaa",
        ])

        hold = next(payload for kind, payload in observations if kind == "hold")
        self.assertEqual(hold, [(1, I2CStage.ADDRESS)] * 8)

        records = [payload for kind, payload in observations if kind == "record"]
        self.assertEqual([record["seq"] for record in records], [1, 2, 3, 4])
        self.assertEqual([record["addr"] for record in records], [0x51, 0x50, 0x50, 0x50])
        self.assertEqual([record["stage"] for record in records], [
            I2CStage.ADDRESS,
            I2CStage.WRITE_DATA,
            I2CStage.STOP,
            I2CStage.BUS,
        ])
        self.assertEqual([record["error"] for record in records], [
            I2CResultError.ADDRESS_NACK,
            I2CResultError.WRITE_DATA_NACK,
            I2CResultError.NONE,
            I2CResultError.BUS_ERROR,
        ])
        self.assertEqual([record["tx_acked"] for record in records], [0, 1, 1, 1])
        self.assertEqual([record["rx_count"] for record in records], [0, 0, 0, 0])
        self.assertEqual([record["nack"] for record in records], [1, 1, 0, 1])
        self.assertEqual([record["bus_error"] for record in records], [0, 0, 0, 1])
        self.assertTrue(all(record["valid"] for record in records))

    def test_long_write_chunks_report_each_acknowledged_range(self):
        pads   = I2CPads()
        dut    = LiteI2C(
            self.sys_clk_freq,
            pads=pads,
            i2c_master_tx_fifo_depth=4,
            i2c_master_rx_fifo_depth=4,
        )
        target   = I2CTarget(pads)
        elements = [
            dict(addr=0x50, data=0x00010203, len_tx=5, len_rx=0),
            dict(addr=0x50, data=0x0405,     len_tx=2, len_rx=0),
        ]
        observations = []
        run_simulation(dut, [
            master_sequence_driver(dut.master, elements, observations),
            target.generator(),
        ])

        self.assertFalse([item for item in observations if item[0] == "timeout"],
                         observations)
        self.assertEqual(target.event_names(), [
            "START", "ADDR 0x50 W",
            "WR 0x00", "WR 0x01", "WR 0x02", "WR 0x03",
            "WR 0x04", "WR 0x05", "STOP",
        ])
        self.assertEqual(target.mem[0:5], [0x01, 0x02, 0x03, 0x04, 0x05])
        records = [payload for kind, payload in observations if kind == "record"]
        self.assertEqual([(r["seq"], r["stage"], r["tx_acked"], r["error"],
                           r["tx_unfinished"]) for r in records], [
            (1, I2CStage.WRITE_DATA, 4, I2CResultError.NONE, 1),
            (2, I2CStage.STOP,        2, I2CResultError.NONE, 0),
        ])

    def test_read_reports_received_byte_range(self):
        pads     = I2CPads()
        dut      = LiteI2C(self.sys_clk_freq, pads=pads,
                           i2c_master_rx_fifo_depth=4)
        target   = I2CTarget(pads)
        elements = [dict(addr=0x50, data=0, len_tx=0, len_rx=2)]
        observations = []
        run_simulation(dut, [
            master_sequence_driver(dut.master, elements, observations),
            target.generator(),
        ])

        self.assertFalse([item for item in observations if item[0] == "timeout"],
                         observations)
        self.assertEqual(target.event_names(), [
            "START", "ADDR 0x50 R", "RD 0xa1 ACK", "RD 0xb2 NACK", "STOP",
        ])
        record = next(payload for kind, payload in observations if kind == "record")
        self.assertEqual(record["data"], 0xa1b2)
        self.assertEqual((record["stage"], record["error"], record["rx_count"],
                          record["tx_acked"], record["nack"], record["bus_error"]),
                         (I2CStage.STOP, I2CResultError.NONE, 2, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
