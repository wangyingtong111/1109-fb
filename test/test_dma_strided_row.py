import unittest

from migen import *

from litex.gen.sim import run_simulation

from litedram.common import LiteDRAMNativeReadPort
from litedram.common import LiteDRAMNativePort
from litedram.frontend.axi import LiteDRAMAXIPort, LiteDRAMAXI2Native
from litedram.frontend.dma import LiteDRAMDMAReader, LiteDRAMImageDMAReader

from test.common import DRAMMemory, timeout_generator


SAMPLE_FRAME = dict(
    base=4,
    row_count=2,
    row_width=3,
    row_stride=8,
    last_width=3,
    limit=0,
    limit_enable=0,
    tail_bytes=0,
)

SAMPLE_OUTPUTS = [
    (1238, 0, 0, 0, 3, 0, 0, 0, 0, 4),
    (1239, 0, 1, 4, 3, 0, 0, 0, 0, 4),
    (1240, 0, 2, 8, 3, 1, 0, 0, 0, 4),
    (1246, 1, 0, 0, 3, 0, 0, 0, 0, 4),
    (1247, 1, 1, 4, 3, 0, 0, 0, 0, 4),
    (1248, 1, 2, 8, 3, 1, 1, 0, 0, 4),
]


def run_image_case(frame, *, use_csr=False, consumer_delay=0, fifo_depth=8, cycles=1200):
    class DUT(Module):
        def __init__(self):
            self.port = LiteDRAMNativeReadPort(address_width=16, data_width=32)
            if use_csr:
                self.submodules.dma = LiteDRAMImageDMAReader(
                    self.port, fifo_depth=fifo_depth, with_csr=True,
                )
            else:
                self.submodules.dma = LiteDRAMDMAReader(
                    self.port, fifo_depth=fifo_depth, image=True,
                )

    dut      = DUT()
    memory   = DRAMMemory(32, 128, init=[1234 + index for index in range(128)])
    commands = []
    outputs  = []

    @passive
    def command_monitor():
        cycle = 0
        while True:
            if (yield dut.port.cmd.valid) and (yield dut.port.cmd.ready):
                commands.append((cycle, (yield dut.port.cmd.addr)))
            cycle += 1
            yield

    @passive
    def output_consumer():
        yield dut.dma.source.ready.eq(consumer_delay == 0)
        if consumer_delay:
            for _ in range(consumer_delay):
                yield
            yield dut.dma.source.ready.eq(1)
        while True:
            if (yield dut.dma.source.valid) and (yield dut.dma.source.ready):
                outputs.append((
                    (yield dut.dma.source.data),
                    (yield dut.dma.source.row),
                    (yield dut.dma.source.beat),
                    (yield dut.dma.source.byte_offset),
                    (yield dut.dma.source.row_words),
                    (yield dut.dma.source.row_last),
                    (yield dut.dma.source.frame_last),
                    (yield dut.dma.source.empty),
                    (yield dut.dma.source.status),
                    (yield dut.dma.source.valid_bytes),
                ))
            yield

    def drive_frame():
        if use_csr:
            yield dut.dma._base.storage.eq(frame["base"] * 4)
            yield dut.dma._row_width.storage.eq(frame["row_width"] * 4)
            yield dut.dma._row_stride.storage.eq(frame["row_stride"] * 4)
            yield dut.dma._row_count.storage.eq(frame["row_count"])
            yield dut.dma._last_width.storage.eq(frame["last_width"] * 4)
            yield dut.dma._limit.storage.eq(frame["limit"] * 4)
            yield dut.dma._limit_enable.storage.eq(frame["limit_enable"])
            yield dut.dma._enable.storage.eq(1)
            for _ in range(500):
                if (yield dut.dma._done.status):
                    break
                yield
            yield dut.dma._enable.storage.eq(0)
        else:
            yield dut.dma.sink.base.eq(frame["base"])
            yield dut.dma.sink.row_count.eq(frame["row_count"])
            yield dut.dma.sink.row_width.eq(frame["row_width"])
            yield dut.dma.sink.row_stride.eq(frame["row_stride"])
            yield dut.dma.sink.last_width.eq(frame["last_width"])
            yield dut.dma.sink.limit.eq(frame["limit"])
            yield dut.dma.sink.limit_enable.eq(frame["limit_enable"])
            yield dut.dma.sink.tail_bytes.eq(frame["tail_bytes"])
            yield dut.dma.sink.valid.eq(1)
            yield
            while not (yield dut.dma.sink.ready):
                yield
            yield dut.dma.sink.valid.eq(0)

        expected = frame["expected_items"]
        for _ in range(cycles):
            if len(outputs) >= expected:
                break
            yield
        for _ in range(16):
            yield

    run_simulation(dut, [
        drive_frame(),
        command_monitor(),
        output_consumer(),
        memory.read_handler(dut.port),
        timeout_generator(cycles + 500),
    ])
    return commands, outputs


class TestDMAStridedRow(unittest.TestCase):
    def test_two_rows_pipeline_without_padding_commands(self):
        frame = {**SAMPLE_FRAME, "expected_items": 6}
        commands, outputs = run_image_case(frame)

        self.assertEqual([address for _, address in commands], [4, 5, 6, 12, 13, 14])
        self.assertEqual(outputs, SAMPLE_OUTPUTS)

        cycles = [cycle for cycle, _ in commands]
        gaps = [right - left for left, right in zip(cycles, cycles[1:])]
        self.assertEqual(gaps, [4, 4, 4, 4, 4])

    def test_csr_frame_uses_byte_geometry(self):
        frame = {**SAMPLE_FRAME, "expected_items": 6}
        commands, outputs = run_image_case(frame, use_csr=True)

        self.assertEqual([address for _, address in commands], [4, 5, 6, 12, 13, 14])
        self.assertEqual(outputs, SAMPLE_OUTPUTS)

    def test_consumer_pause_preserves_row_order_and_metadata(self):
        frame = {**SAMPLE_FRAME, "expected_items": 6}
        commands, outputs = run_image_case(frame, consumer_delay=32)

        self.assertEqual([address for _, address in commands], [4, 5, 6, 12, 13, 14])
        self.assertEqual(outputs, SAMPLE_OUTPUTS)

    def test_permission_boundary_clamps_short_final_row(self):
        frame = {
            **SAMPLE_FRAME,
            "limit": 14,
            "limit_enable": 1,
            "expected_items": 5,
        }
        commands, outputs = run_image_case(frame)

        self.assertEqual([address for _, address in commands], [4, 5, 6, 12, 13])
        self.assertEqual([output[0] for output in outputs], [1238, 1239, 1240, 1246, 1247])
        self.assertEqual([output[1] for output in outputs], [0, 0, 0, 1, 1])
        self.assertEqual([output[4] for output in outputs], [3, 3, 3, 2, 2])
        self.assertEqual([output[8] for output in outputs], [0, 0, 0, 2, 2])
        self.assertEqual(outputs[-1][5:8], (1, 1, 0))
        self.assertNotIn(14, [address for _, address in commands])

    def test_boundary_before_row_reports_empty_limited_row(self):
        frame = {
            **SAMPLE_FRAME,
            "limit": 12,
            "limit_enable": 1,
            "expected_items": 4,
        }
        commands, outputs = run_image_case(frame)

        self.assertEqual([address for _, address in commands], [4, 5, 6])
        self.assertEqual(outputs[:3], SAMPLE_OUTPUTS[:3])
        self.assertEqual(outputs[-1], (0, 1, 0, 0, 0, 1, 1, 1, 4, 0))

    def test_empty_final_row_has_explicit_marker(self):
        frame = {
            **SAMPLE_FRAME,
            "last_width": 0,
            "expected_items": 4,
        }
        commands, outputs = run_image_case(frame)

        self.assertEqual([address for _, address in commands], [4, 5, 6])
        self.assertEqual(outputs[:3], SAMPLE_OUTPUTS[:3])
        self.assertEqual(outputs[-1], (0, 1, 0, 0, 0, 1, 1, 1, 3, 0))

    def test_short_final_row_keeps_byte_position_and_end_state(self):
        frame = {
            **SAMPLE_FRAME,
            "last_width": 2,
            "expected_items": 5,
        }
        commands, outputs = run_image_case(frame, consumer_delay=12)

        self.assertEqual([address for _, address in commands], [4, 5, 6, 12, 13])
        self.assertEqual([output[0] for output in outputs], [1238, 1239, 1240, 1246, 1247])
        self.assertEqual([output[1] for output in outputs], [0, 0, 0, 1, 1])
        self.assertEqual([output[3] for output in outputs], [0, 4, 8, 0, 4])
        self.assertEqual([output[4] for output in outputs], [3, 3, 3, 2, 2])
        self.assertEqual([output[8] for output in outputs], [0, 0, 0, 1, 1])
        self.assertEqual(outputs[-1][5:8], (1, 1, 0))

    def test_axi_frame_address_scaling_and_metadata(self):
        class DUT(Module):
            def __init__(self):
                self.axi_port = LiteDRAMAXIPort(
                    data_width=32, address_width=32, id_width=1,
                )
                self.native_port = LiteDRAMNativePort("both", 32, 32)
                self.submodules.axi2native = LiteDRAMAXI2Native(
                    self.axi_port, self.native_port,
                )
                self.submodules.dma = LiteDRAMDMAReader(
                    self.axi_port, fifo_depth=8, image=True,
                )

        dut      = DUT()
        memory   = DRAMMemory(32, 128, init=[1234 + index for index in range(128)])
        commands = []
        outputs  = []

        @passive
        def command_monitor():
            while True:
                if (yield dut.native_port.cmd.valid) and (yield dut.native_port.cmd.ready):
                    commands.append((yield dut.native_port.cmd.addr))
                yield

        @passive
        def output_consumer():
            yield dut.dma.source.ready.eq(1)
            while True:
                if (yield dut.dma.source.valid):
                    outputs.append((
                        (yield dut.dma.source.data),
                        (yield dut.dma.source.row),
                        (yield dut.dma.source.beat),
                        (yield dut.dma.source.byte_offset),
                        (yield dut.dma.source.row_last),
                        (yield dut.dma.source.frame_last),
                        (yield dut.dma.source.empty),
                        (yield dut.dma.source.status),
                    ))
                yield

        def drive_frame():
            yield dut.dma.sink.base.eq(4)
            yield dut.dma.sink.row_count.eq(2)
            yield dut.dma.sink.row_width.eq(3)
            yield dut.dma.sink.row_stride.eq(8)
            yield dut.dma.sink.last_width.eq(3)
            yield dut.dma.sink.limit.eq(0)
            yield dut.dma.sink.limit_enable.eq(0)
            yield dut.dma.sink.tail_bytes.eq(0)
            yield dut.dma.sink.valid.eq(1)
            yield
            while not (yield dut.dma.sink.ready):
                yield
            yield dut.dma.sink.valid.eq(0)
            for _ in range(1000):
                if len(outputs) == 6:
                    break
                yield

        run_simulation(dut, [
            drive_frame(),
            command_monitor(),
            output_consumer(),
            memory.read_handler(dut.native_port),
            timeout_generator(2000),
        ])

        self.assertEqual(commands, [4, 5, 6, 12, 13, 14])
        self.assertEqual([item[0] for item in outputs], [1238, 1239, 1240, 1246, 1247, 1248])
        self.assertEqual([item[1] for item in outputs], [0, 0, 0, 1, 1, 1])
        self.assertEqual([item[3] for item in outputs], [0, 4, 8, 0, 4, 8])
        self.assertEqual([item[4] for item in outputs], [0, 0, 1, 0, 0, 1])
        self.assertEqual([item[5] for item in outputs], [0, 0, 0, 0, 0, 1])
