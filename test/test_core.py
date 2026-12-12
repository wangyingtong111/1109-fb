#
# This file is part of LiteSDCard.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.soc.interconnect import stream

from litesdcard.common import *
from litesdcard.core import SDCore


def _crc7(data):
    crc = 0
    for byte in data:
        for i in range(8):
            bit = ((byte >> (7 - i)) & 1) ^ ((crc >> 6) & 1)
            crc = (crc << 1) & 0x7f
            if bit:
                crc ^= 0x09
    return crc


class _FakePHY:
    def __init__(self):
        self.cmdw = _EndpointPair(
            sink_layout=[("data", 8), ("cmd_type", 2)],
        )
        self.cmdr = _EndpointPair(
            sink_layout=[("cmd_type", 2), ("data_type", 2), ("length", 8)],
            source_layout=[("data", 8), ("status", 3)],
        )
        self.dataw = _EndpointPair(
            sink_layout=[("data", 8), ("last_block", 1)],
            source_layout=[("status", 3)],
        )
        self.datar = _EndpointPair(
            sink_layout=[("block_length", 10)],
            source_layout=[("data", 8), ("status", 3), ("drop", 1)],
        )
        self.datar.abort = Signal()


class _EndpointPair:
    def __init__(self, sink_layout, source_layout=None):
        self.sink = stream.Endpoint(sink_layout)
        if source_layout is not None:
            self.source = stream.Endpoint(source_layout)


class TestSDCore(unittest.TestCase):
    def test_read_data_reception_starts_during_cmd_response(self):
        phy = _FakePHY()
        dut = SDCore(phy)

        early_datar_start = []
        read_data         = []

        def host_gen():
            yield dut.block_length.storage.eq(1)
            yield dut.block_count.storage.eq(1)
            yield dut.cmd_command.fields.cmd_type.eq(SDCARD_CTRL_RESPONSE_SHORT)
            yield dut.cmd_command.fields.data_type.eq(SDCARD_CTRL_DATA_TRANSFER_READ)
            yield dut.cmd_command.fields.cmd.eq(17)
            yield dut.source.ready.eq(1)
            yield dut.cmd_send.wr_stb.eq(1)
            yield
            yield dut.cmd_send.wr_stb.eq(0)

            for _ in range(128):
                if (yield dut.source.valid):
                    read_data.append((yield dut.source.data))
                    break
                yield

        def cmdw_gen():
            yield phy.cmdw.sink.ready.eq(1)
            for _ in range(128):
                yield

        def cmdr_gen():
            response = [0x11, 0x22, 0x33, 0x44, 0x55, 0x66]
            while (yield phy.cmdr.sink.valid) == 0:
                yield

            for i, data in enumerate(response):
                yield phy.cmdr.source.data.eq(data)
                yield phy.cmdr.source.status.eq(SDCARD_STREAM_STATUS_OK)
                yield phy.cmdr.source.last.eq(i == len(response) - 1)
                yield phy.cmdr.source.valid.eq(1)
                if i < len(response) - 1 and (yield phy.datar.sink.valid):
                    early_datar_start.append(True)
                yield
                while (yield phy.cmdr.source.ready) == 0:
                    yield
                yield phy.cmdr.source.valid.eq(0)
                yield

        def datar_gen():
            while (yield phy.datar.sink.valid) == 0:
                yield

            yield phy.datar.source.data.eq(0xa5)
            yield phy.datar.source.status.eq(SDCARD_STREAM_STATUS_OK)
            yield phy.datar.source.drop.eq(0)
            yield phy.datar.source.first.eq(1)
            yield phy.datar.source.last.eq(1)
            yield phy.datar.source.valid.eq(1)
            while (yield phy.datar.source.ready) == 0:
                yield
            yield phy.datar.sink.ready.eq(1)
            yield
            yield phy.datar.source.valid.eq(0)
            yield phy.datar.sink.ready.eq(0)

        run_simulation(dut, [host_gen(), cmdw_gen(), cmdr_gen(), datar_gen()])

        self.assertEqual(early_datar_start, [True])
        self.assertEqual(read_data, [0xa5])

    def _run_write_block_delimiter(self, block_length, block_count):
        phy = _FakePHY()
        dut = SDCore(phy)

        last_positions = []

        def host_gen():
            yield dut.block_length.storage.eq(block_length)
            yield dut.block_count.storage.eq(block_count)
            yield dut.cmd_command.fields.cmd_type.eq(SDCARD_CTRL_RESPONSE_SHORT)
            yield dut.cmd_command.fields.data_type.eq(SDCARD_CTRL_DATA_TRANSFER_WRITE)
            yield dut.cmd_command.fields.cmd.eq(25)
            yield dut.cmd_send.wr_stb.eq(1)
            yield
            yield dut.cmd_send.wr_stb.eq(0)

        def cmdw_gen():
            yield phy.cmdw.sink.ready.eq(1)
            for _ in range(32):
                yield

        def cmdr_gen():
            for _ in range(64):
                if (yield phy.cmdr.sink.valid):
                    break
                yield
            for i in range(6):
                yield phy.cmdr.source.status.eq(SDCARD_STREAM_STATUS_OK)
                yield phy.cmdr.source.last.eq(i == 5)
                yield phy.cmdr.source.valid.eq(1)
                yield
            yield phy.cmdr.source.valid.eq(0)

        def sink_gen():
            yield dut.sink.valid.eq(1)
            yield phy.dataw.sink.ready.eq(1)
            n = 0
            for _ in range(block_length*block_count + 256):
                if (yield phy.dataw.sink.valid) & (yield phy.dataw.sink.ready):
                    if (yield phy.dataw.sink.last):
                        last_positions.append(n)
                    n += 1
                    if n == block_length*block_count:
                        break
                yield
            yield dut.sink.valid.eq(0)

        run_simulation(dut, [host_gen(), cmdw_gen(), cmdr_gen(), sink_gen()])
        return last_positions

    def test_write_block_delimiter_512(self):
        last_positions = self._run_write_block_delimiter(block_length=512, block_count=2)
        self.assertEqual(last_positions, [511, 1023])

    def test_write_block_delimiter_above_512(self):
        last_positions = self._run_write_block_delimiter(block_length=1023, block_count=2)
        self.assertEqual(last_positions, [1022, 2045])

    def _run_cmd_response(self, response, status=SDCARD_STREAM_STATUS_OK, crc=1, cmd_type=SDCARD_CTRL_RESPONSE_SHORT, data_type=SDCARD_CTRL_DATA_TRANSFER_NONE):
        phy = _FakePHY()
        dut = SDCore(phy)
        idle = dut.fsm.ongoing("IDLE")

        cmd_event = []

        def host_gen():
            yield dut.cmd_command.fields.cmd_type.eq(cmd_type)
            yield dut.cmd_command.fields.crc.eq(crc)
            yield dut.cmd_command.fields.data_type.eq(data_type)
            yield dut.cmd_command.fields.cmd.eq(13)
            yield dut.block_length.storage.eq(512)
            yield dut.block_count.storage.eq(1)
            yield dut.cmd_send.wr_stb.eq(1)
            yield
            yield dut.cmd_send.wr_stb.eq(0)
            for _ in range(64):
                if (yield idle) == 0:
                    break
                yield
            for _ in range(64):
                if (yield idle) == 1:
                    break
                yield
            yield
            cmd_event.append({
                "done"    : (yield dut.cmd_event.fields.done),
                "error"   : (yield dut.cmd_event.fields.error),
                "timeout" : (yield dut.cmd_event.fields.timeout),
                "crc"     : (yield dut.cmd_event.fields.crc),
                "data_error" : (yield dut.data_event.fields.error),
            })

        def cmdw_gen():
            yield phy.cmdw.sink.ready.eq(1)
            for _ in range(32):
                yield

        def cmdr_gen():
            for _ in range(64):
                if (yield phy.cmdr.sink.valid):
                    break
                yield
            for i, data in enumerate(response):
                yield phy.cmdr.source.data.eq(data)
                yield phy.cmdr.source.status.eq(status)
                yield phy.cmdr.source.last.eq(i == len(response) - 1)
                yield phy.cmdr.source.valid.eq(1)
                yield
                while (yield phy.cmdr.source.ready) == 0:
                    yield
            yield phy.cmdr.source.valid.eq(0)

        run_simulation(dut, [host_gen(), cmdw_gen(), cmdr_gen()])
        self.assertEqual(len(cmd_event), 1)
        return cmd_event[0]

    def test_cmd_event_crc_ok(self):
        response = [0x0d, 0x00, 0x00, 0x09, 0x00]
        response.append((_crc7(response) << 1) | 1)
        event = self._run_cmd_response(response)
        self.assertEqual(event, {"done": 1, "error": 0, "timeout": 0, "crc": 0, "data_error": 0})

    def test_cmd_event_crc_error(self):
        response = [0x0d, 0x00, 0x00, 0x09, 0x00]
        response.append(((_crc7(response) ^ 0x01) << 1) | 1)
        event = self._run_cmd_response(response)
        self.assertEqual(event, {"done": 1, "error": 1, "timeout": 0, "crc": 1, "data_error": 0})

    def test_cmd_event_crc_long_response(self):
        cid      = list(range(0x10, 0x10 + 15))
        response = [0x3f] + cid + [(_crc7(cid) << 1) | 1] # R2: CRC7 over CID/CSD only.
        event = self._run_cmd_response(response, cmd_type=SDCARD_CTRL_RESPONSE_LONG)
        self.assertEqual(event, {"done": 1, "error": 0, "timeout": 0, "crc": 0, "data_error": 0})
        response[-1] ^= 0x02
        event = self._run_cmd_response(response, cmd_type=SDCARD_CTRL_RESPONSE_LONG)
        self.assertEqual(event, {"done": 1, "error": 1, "timeout": 0, "crc": 1, "data_error": 0})

    def test_write_timeout_sets_data_timeout(self):
        phy = _FakePHY()
        dut = SDCore(phy)
        idle = dut.fsm.ongoing("IDLE")
        write = dut.fsm.ongoing("DATA-WRITE")

        data_event = []

        def host_gen():
            yield dut.block_length.storage.eq(512)
            yield dut.block_count.storage.eq(4)
            yield dut.cmd_command.fields.cmd_type.eq(SDCARD_CTRL_RESPONSE_SHORT)
            yield dut.cmd_command.fields.data_type.eq(SDCARD_CTRL_DATA_TRANSFER_WRITE)
            yield dut.cmd_command.fields.cmd.eq(25)
            yield dut.sink.valid.eq(1)
            yield dut.cmd_send.wr_stb.eq(1)
            yield
            yield dut.cmd_send.wr_stb.eq(0)
            for _ in range(64):
                if (yield write):
                    break
                yield
            for _ in range(64):
                if (yield idle):
                    break
                yield
            yield
            data_event.append({
                "done"    : (yield dut.data_event.fields.done),
                "error"   : (yield dut.data_event.fields.error),
                "timeout" : (yield dut.data_event.fields.timeout),
                "crc"     : (yield dut.data_event.fields.crc),
            })

        def cmdw_gen():
            yield phy.cmdw.sink.ready.eq(1)
            for _ in range(32):
                yield

        def cmdr_gen():
            for _ in range(64):
                if (yield phy.cmdr.sink.valid):
                    break
                yield
            for i in range(6):
                yield phy.cmdr.source.status.eq(SDCARD_STREAM_STATUS_OK)
                yield phy.cmdr.source.last.eq(i == 5)
                yield phy.cmdr.source.valid.eq(1)
                yield
            yield phy.cmdr.source.valid.eq(0)

        def dataw_gen():
            # PHY reports a Write Timeout (card busy) on the first block.
            for _ in range(64):
                if (yield phy.dataw.sink.valid):
                    break
                yield
            for _ in range(4):
                yield
            yield phy.dataw.source.status.eq(SDCARD_STREAM_STATUS_TIMEOUT)
            yield phy.dataw.source.valid.eq(1)
            yield
            yield phy.dataw.source.valid.eq(0)

        run_simulation(dut, [host_gen(), cmdw_gen(), cmdr_gen(), dataw_gen()])
        self.assertEqual(data_event, [{"done": 1, "error": 0, "timeout": 1, "crc": 0}])

    def test_cmd_event_crc_check_disabled(self):
        response = [0x3f, 0xff, 0xff, 0xff, 0xff, 0xff] # R3 (OCR): no CRC.
        event = self._run_cmd_response(response, crc=0)
        self.assertEqual(event, {"done": 1, "error": 0, "timeout": 0, "crc": 0, "data_error": 0})

    def test_cmd_event_crc_error_data_cmd(self):
        response = [0x11, 0x00, 0x00, 0x09, 0x00]
        response.append(((_crc7(response) ^ 0x01) << 1) | 1)
        for data_type in [SDCARD_CTRL_DATA_TRANSFER_READ, SDCARD_CTRL_DATA_TRANSFER_WRITE]:
            event = self._run_cmd_response(response, data_type=data_type)
            self.assertEqual(event, {"done": 1, "error": 1, "timeout": 0, "crc": 1, "data_error": 1})

    def test_cmd_event_timeout_data_cmd(self):
        event = self._run_cmd_response([0x00], status=SDCARD_STREAM_STATUS_TIMEOUT,
            data_type=SDCARD_CTRL_DATA_TRANSFER_READ)
        self.assertEqual(event, {"done": 1, "error": 1, "timeout": 1, "crc": 0, "data_error": 1})

    def test_cmd_event_timeout(self):
        event = self._run_cmd_response([0x00], status=SDCARD_STREAM_STATUS_TIMEOUT)
        self.assertEqual(event, {"done": 1, "error": 1, "timeout": 1, "crc": 0, "data_error": 0})


    def test_zero_block_count_data_cmd(self):
        for data_type in [SDCARD_CTRL_DATA_TRANSFER_READ, SDCARD_CTRL_DATA_TRANSFER_WRITE]:
            phy  = _FakePHY()
            dut  = SDCore(phy)
            idle = dut.fsm.ongoing("IDLE")

            data_done = []
            control_observations = []
            dataw_requests = []

            def host_gen():
                yield dut.block_length.storage.eq(512)
                yield dut.block_count.storage.eq(0)
                yield dut.cmd_command.fields.cmd_type.eq(SDCARD_CTRL_RESPONSE_SHORT)
                yield dut.cmd_command.fields.data_type.eq(data_type)
                yield dut.cmd_command.fields.cmd.eq(18)
                yield dut.cmd_send.wr_stb.eq(1)
                yield
                yield dut.cmd_send.wr_stb.eq(0)
                for _ in range(64):
                    if (yield idle) == 0:
                        break
                    yield
                for _ in range(256):
                    if (yield idle) == 1:
                        break
                    yield
                yield
                data_done.append((yield dut.data_event.fields.done))
                control_observations.append((
                    (yield dut.control_status.fields.control_done),
                    (yield dut.control_status.fields.control_ok),
                    (yield dut.control_status.fields.zero_block),
                    (yield dut.control_command_id.status),
                    (yield dut.data_progress.fields.blocks),
                ))

            def cmdw_gen():
                yield phy.cmdw.sink.ready.eq(1)
                for _ in range(32):
                    yield

            def cmdr_gen():
                for _ in range(64):
                    if (yield phy.cmdr.sink.valid):
                        break
                    yield
                for i in range(6):
                    yield phy.cmdr.source.status.eq(SDCARD_STREAM_STATUS_OK)
                    yield phy.cmdr.source.last.eq(i == 5)
                    yield phy.cmdr.source.valid.eq(1)
                    yield
                yield phy.cmdr.source.valid.eq(0)

            def dataw_monitor_gen():
                for _ in range(200):
                    if (yield phy.dataw.sink.valid):
                        dataw_requests.append(1)
                    yield

            run_simulation(dut, [host_gen(), cmdw_gen(), cmdr_gen(), dataw_monitor_gen()])
            self.assertEqual(data_done, [1])
            self.assertEqual(control_observations, [(1, 1, 1, 1, 0)])
            self.assertEqual(dataw_requests, [])

    def _run_zero_control_then_read(self, zero_status="ok", inject_stale=False):
        phy  = _FakePHY()
        dut  = SDCore(phy)
        idle = dut.fsm.ongoing("IDLE")

        observations        = []
        read_data           = []
        datar_command_ids   = []
        stale_observations  = []
        control_latency     = []
        waiting_seen        = []

        def host_gen():
            # First command: a zero-block read used as a configuration control check.
            yield dut.block_length.storage.eq(4)
            yield dut.block_count.storage.eq(0)
            yield dut.cmd_argument.storage.eq(0xAAAAAAAA)
            yield dut.cmd_command.fields.cmd_type.eq(SDCARD_CTRL_RESPONSE_SHORT)
            yield dut.cmd_command.fields.crc.eq(0)
            yield dut.cmd_command.fields.data_type.eq(SDCARD_CTRL_DATA_TRANSFER_READ)
            yield dut.cmd_command.fields.cmd.eq(18)
            yield dut.cmd_send.wr_stb.eq(1)
            yield
            yield dut.cmd_send.wr_stb.eq(0)

            for _ in range(128):
                if (yield idle) == 0:
                    break
                yield
            for _ in range(128):
                if (yield idle) == 1:
                    break
                yield
            for _ in range(4):
                yield
            observations.append({
                "cmd_done":        (yield dut.cmd_event.fields.done),
                "cmd_error":       (yield dut.cmd_event.fields.error),
                "cmd_timeout":     (yield dut.cmd_event.fields.timeout),
                "cmd_crc":         (yield dut.cmd_event.fields.crc),
                "data_done":       (yield dut.data_event.fields.done),
                "data_error":      (yield dut.data_event.fields.error),
                "data_timeout":    (yield dut.data_event.fields.timeout),
                "data_crc":        (yield dut.data_event.fields.crc),
                "control_done":    (yield dut.control_status.fields.control_done),
                "control_ok":       (yield dut.control_status.fields.control_ok),
                "control_error":    (yield dut.control_status.fields.control_error),
                "control_timeout": (yield dut.control_status.fields.control_timeout),
                "control_crc":      (yield dut.control_status.fields.control_crc),
                "control_id":       (yield dut.control_command_id.status),
                "command_id":       (yield dut.command_id.status),
                "data_blocks":      (yield dut.data_progress.fields.blocks),
                "fifo_level":       (yield dut.data_read_fifo.level),
            })

            # Second command: one real read with its own address, count and payload range.
            yield dut.block_length.storage.eq(4)
            yield dut.block_count.storage.eq(1)
            yield dut.cmd_argument.storage.eq(0xBBBBBBBB)
            yield dut.cmd_command.fields.cmd_type.eq(SDCARD_CTRL_RESPONSE_SHORT)
            yield dut.cmd_command.fields.crc.eq(0)
            yield dut.cmd_command.fields.data_type.eq(SDCARD_CTRL_DATA_TRANSFER_READ)
            yield dut.cmd_command.fields.cmd.eq(17)
            yield dut.source.ready.eq(1)
            yield dut.cmd_send.wr_stb.eq(1)
            yield
            yield dut.cmd_send.wr_stb.eq(0)

            for _ in range(256):
                if (yield idle) == 0:
                    break
                yield
            for _ in range(256):
                if (yield idle) == 1:
                    break
                yield
            for _ in range(4):
                yield
            observations.append({
                "cmd_done":        (yield dut.cmd_event.fields.done),
                "cmd_error":       (yield dut.cmd_event.fields.error),
                "cmd_timeout":     (yield dut.cmd_event.fields.timeout),
                "cmd_crc":         (yield dut.cmd_event.fields.crc),
                "data_done":       (yield dut.data_event.fields.done),
                "data_error":      (yield dut.data_event.fields.error),
                "data_timeout":    (yield dut.data_event.fields.timeout),
                "data_crc":        (yield dut.data_event.fields.crc),
                "control_done":    (yield dut.control_status.fields.control_done),
                "control_ok":       (yield dut.control_status.fields.control_ok),
                "control_error":    (yield dut.control_status.fields.control_error),
                "control_timeout": (yield dut.control_status.fields.control_timeout),
                "control_crc":      (yield dut.control_status.fields.control_crc),
                "control_id":       (yield dut.control_command_id.status),
                "command_id":       (yield dut.command_id.status),
                "data_blocks":      (yield dut.data_progress.fields.blocks),
                "fifo_level":       (yield dut.data_read_fifo.level),
            })

        def cmdw_gen():
            yield phy.cmdw.sink.ready.eq(1)
            for _ in range(512):
                yield

        def cmdr_gen():
            responses = [
                ("zero", 18, 0xAAAAAAAA, zero_status),
                ("data", 17, 0xBBBBBBBB, "ok"),
            ]
            for _label, cmd, argument, status in responses:
                for _ in range(128):
                    if (yield phy.cmdr.sink.valid):
                        break
                    yield
                if status == "timeout":
                    response = [0x00]
                    stream_status = SDCARD_STREAM_STATUS_TIMEOUT
                else:
                    response = [cmd << 6,
                                (argument >> 24) & 0xff,
                                (argument >> 16) & 0xff,
                                (argument >> 8) & 0xff,
                                argument & 0xff,
                                0x00] # CRC check is disabled in this fixture.
                    stream_status = SDCARD_STREAM_STATUS_OK
                for i, byte in enumerate(response):
                    yield phy.cmdr.source.data.eq(byte)
                    yield phy.cmdr.source.status.eq(stream_status)
                    yield phy.cmdr.source.last.eq(i == len(response) - 1)
                    yield phy.cmdr.source.valid.eq(1)
                    yield
                    while (yield phy.cmdr.source.ready) == 0:
                        yield
                    yield phy.cmdr.source.valid.eq(0)
                    yield
                for _ in range(4):
                    yield

        def datar_gen():
            # The zero-block command must never arm the PHY data reader. Wait for the real command.
            for _ in range(256):
                if (yield phy.datar.sink.valid):
                    break
                yield
            for i, byte in enumerate([0xA1, 0xA2, 0xA3, 0xA4]):
                yield phy.datar.source.data.eq(byte)
                yield phy.datar.source.status.eq(SDCARD_STREAM_STATUS_OK)
                yield phy.datar.source.drop.eq(0)
                yield phy.datar.source.first.eq(i == 0)
                yield phy.datar.source.last.eq(i == 3)
                yield phy.datar.source.valid.eq(1)
                yield
                while (yield phy.datar.source.ready) == 0:
                    yield
                yield phy.datar.source.valid.eq(0)
                yield
            # PHY block-request acknowledgement after the final block beat.
            yield phy.datar.sink.ready.eq(1)
            yield
            yield phy.datar.sink.ready.eq(0)

        def source_gen():
            for _ in range(320):
                if (yield dut.source.valid):
                    read_data.append((yield dut.source.data))
                yield

        def monitor_gen():
            terminal_cycle = None
            for cycle in range(280):
                if (yield phy.datar.sink.valid):
                    datar_command_ids.append((yield dut.command_id.status))
                cmdr_valid = (yield phy.cmdr.source.valid)
                cmdr_last  = (yield phy.cmdr.source.last)
                cmdr_ready = (yield phy.cmdr.source.ready)
                control_done = (yield dut.control_status.fields.control_done)
                if (yield dut.control_status.fields.waiting):
                    waiting_seen.append(1)
                if cmdr_valid and cmdr_last and cmdr_ready:
                    terminal_cycle = cycle
                if terminal_cycle is not None and cycle <= terminal_cycle + 4:
                    control_latency.append((cycle - terminal_cycle, control_done))
                yield

        def stale_readback_gen():
            # A slow error readback is presented while the zero-block control command is active.
            for _ in range(128):
                if (yield dut.command_id.status) == 1:
                    break
                yield
            for _ in range(10):
                yield phy.datar.source.data.eq(0xEE)
                yield phy.datar.source.status.eq(SDCARD_STREAM_STATUS_TIMEOUT)
                yield phy.datar.source.drop.eq(0)
                yield phy.datar.source.first.eq(1)
                yield phy.datar.source.last.eq(1)
                yield phy.datar.source.valid.eq(1)
                stale_observations.append((
                    (yield phy.datar.source.ready),
                    (yield dut.data_read_fifo.level),
                ))
                yield
            yield phy.datar.source.valid.eq(0)

        generators = [host_gen(), cmdw_gen(), cmdr_gen(), datar_gen(), source_gen(), monitor_gen()]
        if inject_stale:
            generators.append(stale_readback_gen())
        run_simulation(dut, generators)
        return {
            "observations":       observations,
            "read_data":          read_data,
            "datar_command_ids":  datar_command_ids,
            "stale_observations": stale_observations,
            "control_latency":    control_latency,
            "waiting_seen":       waiting_seen,
        }

    def test_zero_control_completes_independently_before_real_read(self):
        result = self._run_zero_control_then_read("ok")
        zero, data = result["observations"]

        # The historical standalone zero-block completion remains available through data_event.
        self.assertEqual(zero["cmd_done"], 1)
        self.assertEqual(zero["data_done"], 1)
        self.assertEqual(zero["control_done"], 1)
        self.assertEqual(zero["control_ok"], 1)
        self.assertEqual(zero["control_error"], 0)
        self.assertEqual(zero["control_timeout"], 0)
        self.assertEqual(zero["control_crc"], 0)
        self.assertEqual(zero["control_id"], 1)
        self.assertEqual(zero["command_id"], 1)
        self.assertEqual(zero["data_blocks"], 0)
        self.assertEqual(zero["fifo_level"], 0)
        self.assertTrue(any(offset <= 2 and done == 1
                            for offset, done in result["control_latency"]))
        self.assertTrue(result["waiting_seen"])

        # Zero never arms the PHY data reader; every observed read request belongs to command 2.
        self.assertTrue(result["datar_command_ids"])
        self.assertEqual(set(result["datar_command_ids"]), {2})

        # The following real read keeps its own command identity and delivers its four bytes.
        self.assertEqual(data["cmd_done"], 1)
        self.assertEqual(data["cmd_error"], 0)
        self.assertEqual(data["cmd_timeout"], 0)
        self.assertEqual(data["cmd_crc"], 0)
        self.assertEqual(data["data_done"], 1)
        self.assertEqual(data["data_error"], 0)
        self.assertEqual(data["data_timeout"], 0)
        self.assertEqual(data["data_crc"], 0)
        self.assertEqual(data["command_id"], 2)
        self.assertEqual(data["data_blocks"], 1)
        self.assertEqual(data["fifo_level"], 0)
        self.assertEqual(result["read_data"], [0xA1, 0xA2, 0xA3, 0xA4])

        # The retained zero-control result is not overwritten by the later data command.
        self.assertEqual(data["control_done"], 1)
        self.assertEqual(data["control_ok"], 1)
        self.assertEqual(data["control_error"], 0)
        self.assertEqual(data["control_timeout"], 0)
        self.assertEqual(data["control_crc"], 0)
        self.assertEqual(data["control_id"], 1)

    def test_zero_control_error_is_retained_before_real_read(self):
        result = self._run_zero_control_then_read("timeout")
        zero, data = result["observations"]

        self.assertEqual(zero["cmd_done"], 1)
        self.assertEqual(zero["cmd_error"], 1)
        self.assertEqual(zero["cmd_timeout"], 1)
        self.assertEqual(zero["data_done"], 1)
        self.assertEqual(zero["data_error"], 1)
        self.assertEqual(zero["data_timeout"], 0) # Response timeout reports cmd_timeout plus data_error.
        self.assertEqual(zero["control_done"], 1)
        self.assertEqual(zero["control_ok"], 0)
        self.assertEqual(zero["control_error"], 1)
        self.assertEqual(zero["control_timeout"], 1)
        self.assertEqual(zero["control_crc"], 0)
        self.assertEqual(zero["control_id"], 1)

        self.assertEqual(data["cmd_done"], 1)
        self.assertEqual(data["cmd_error"], 0)
        self.assertEqual(data["cmd_timeout"], 0)
        self.assertEqual(data["data_done"], 1)
        self.assertEqual(data["data_error"], 0)
        self.assertEqual(data["data_timeout"], 0)
        self.assertEqual(data["data_crc"], 0)
        self.assertEqual(data["command_id"], 2)
        self.assertEqual(data["data_blocks"], 1)
        self.assertEqual(result["read_data"], [0xA1, 0xA2, 0xA3, 0xA4])

        # The failed zero-check result stays independently readable after the successful data read.
        self.assertEqual(data["control_done"], 1)
        self.assertEqual(data["control_ok"], 0)
        self.assertEqual(data["control_error"], 1)
        self.assertEqual(data["control_timeout"], 1)
        self.assertEqual(data["control_crc"], 0)
        self.assertEqual(data["control_id"], 1)

    def test_late_zero_readback_cannot_enter_next_read_fifo(self):
        result = self._run_zero_control_then_read("ok", inject_stale=True)

        self.assertTrue(result["stale_observations"])
        self.assertTrue(all(ready == 0 and fifo_level == 0
                            for ready, fifo_level in result["stale_observations"]))
        self.assertEqual(set(result["datar_command_ids"]), {2})
        self.assertEqual(result["read_data"], [0xA1, 0xA2, 0xA3, 0xA4])
        _zero, data = result["observations"]
        self.assertEqual(data["data_blocks"], 1)
        self.assertEqual(data["data_timeout"], 0)

    def _run_read_cmd_error(self, response, status):
        phy  = _FakePHY()
        dut  = SDCore(phy)
        idle = dut.fsm.ongoing("IDLE")

        armed = []
        abort = []

        def host_gen():
            yield dut.block_length.storage.eq(512)
            yield dut.block_count.storage.eq(1)
            yield dut.cmd_command.fields.cmd_type.eq(SDCARD_CTRL_RESPONSE_SHORT)
            yield dut.cmd_command.fields.crc.eq(1)
            yield dut.cmd_command.fields.data_type.eq(SDCARD_CTRL_DATA_TRANSFER_READ)
            yield dut.cmd_command.fields.cmd.eq(17)
            yield dut.cmd_send.wr_stb.eq(1)
            yield
            yield dut.cmd_send.wr_stb.eq(0)

        def cmdw_gen():
            yield phy.cmdw.sink.ready.eq(1)
            for _ in range(32):
                yield

        def cmdr_gen():
            for _ in range(64):
                if (yield phy.cmdr.sink.valid):
                    break
                yield
            for i, data in enumerate(response):
                yield phy.cmdr.source.data.eq(data)
                yield phy.cmdr.source.status.eq(status)
                yield phy.cmdr.source.last.eq(i == len(response) - 1)
                yield phy.cmdr.source.valid.eq(1)
                yield
            yield phy.cmdr.source.valid.eq(0)

        def datar_gen():
            # Data reader accepts the block request issued in CMD-RESPONSE.
            for _ in range(64):
                if (yield phy.datar.sink.valid):
                    armed.append(True)
                    break
                yield
            for _ in range(64):
                if (yield phy.datar.abort):
                    abort.append((yield idle))
                yield

        run_simulation(dut, [host_gen(), cmdw_gen(), cmdr_gen(), datar_gen()])
        return armed, abort

    def test_read_cmd_timeout_aborts_datar(self):
        armed, abort = self._run_read_cmd_error([0x00], SDCARD_STREAM_STATUS_TIMEOUT)
        self.assertEqual(armed, [True])
        self.assertEqual(len(abort), 1)

    def test_read_cmd_crc_error_aborts_datar(self):
        response = [0x11, 0x00, 0x00, 0x09, 0x00]
        response.append(((_crc7(response) ^ 0x01) << 1) | 1)
        armed, abort = self._run_read_cmd_error(response, SDCARD_STREAM_STATUS_OK)
        self.assertEqual(armed, [True])
        self.assertEqual(len(abort), 1)

if __name__ == "__main__":
    unittest.main()
