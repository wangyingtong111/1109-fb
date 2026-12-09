import unittest

from migen import Module, run_simulation

from litedram.common import LiteDRAMNativeWritePort
from litedram.common import LiteDRAMNativeReadPort
from litedram.frontend.fifo import LiteDRAMFIFO
from test.common import timeout_generator


class ThreeSlotFIFODUT(Module):
    def __init__(self):
        self.write_port = LiteDRAMNativeWritePort(address_width=6, data_width=32)
        self.read_port = LiteDRAMNativeReadPort(address_width=6, data_width=32)
        # 12 bytes / 4 bytes per native word = three physical ring slots.
        self.submodules.fifo = LiteDRAMFIFO(
            data_width=32,
            base=0,
            depth=12,
            write_port=self.write_port,
            read_port=self.read_port,
        )
        self.ctrl = self.fifo.dram_fifo.ctrl


def simulate_three_slot_case(n, write_ready_cycle, source_ready_cycle, cycles=140):
    dut = ThreeSlotFIFODUT()
    commands = []
    accepted = []
    delivered = []
    final_ctrl = {}
    max_occupied = 0

    def memory():
        nonlocal max_occupied
        write_queue = []
        read_queue = []
        committed = {}

        for cycle in range(cycles):
            yield dut.write_port.cmd.ready.eq(1)
            yield dut.read_port.cmd.ready.eq(1)
            yield dut.write_port.wdata.ready.eq(int(cycle >= write_ready_cycle))
            yield dut.read_port.rdata.valid.eq(bool(read_queue))
            if read_queue:
                address, data = read_queue.pop(0)
                yield dut.read_port.rdata.data.eq(data)

            yield
            max_occupied = max(max_occupied, (yield dut.ctrl.occupied))

            if (yield dut.write_port.cmd.valid) and (yield dut.write_port.cmd.ready):
                address = (yield dut.write_port.cmd.addr)
                write_queue.append(address)
                commands.append((cycle, "write", address))

            if (yield dut.read_port.cmd.valid) and (yield dut.read_port.cmd.ready):
                address = (yield dut.read_port.cmd.addr)
                data = committed.get(address, 0xDDDD0000 | address)
                read_queue.append((address, data))
                commands.append((cycle, "read", address))

            if write_queue and (yield dut.write_port.wdata.valid) and \
                    (yield dut.write_port.wdata.ready):
                address = write_queue.pop(0)
                data = (yield dut.write_port.wdata.data)
                committed[address] = data
                commands.append((cycle, "commit", address))

    def user():
        if source_ready_cycle < 0:
            yield dut.fifo.source.ready.eq(1)

        next_index = 0
        for cycle in range(cycles):
            if cycle == source_ready_cycle:
                yield dut.fifo.source.ready.eq(1)

            yield dut.fifo.sink.valid.eq(next_index < n)
            yield dut.fifo.sink.data.eq(100 + next_index)
            yield

            if (yield dut.fifo.sink.valid) and (yield dut.fifo.sink.ready):
                accepted.append((yield dut.fifo.sink.data))
                next_index += 1

            if (yield dut.fifo.source.valid) and (yield dut.fifo.source.ready):
                delivered.append((yield dut.fifo.source.data))

        final_ctrl.update({
            "input":      (yield dut.ctrl.input_count),
            "write":      (yield dut.ctrl.write_count),
            "read_issue": (yield dut.ctrl.read_issue_count),
            "read_done":  (yield dut.ctrl.read_done_count),
            "occupied":   (yield dut.ctrl.occupied),
        })

    run_simulation(dut, [user(), memory(), timeout_generator(cycles + 60)])
    return {
        "commands": commands,
        "accepted": accepted,
        "delivered": delivered,
        "final_ctrl": final_ctrl,
        "max_occupied": max_occupied,
    }


class TestDeferredDRAMFIFO(unittest.TestCase):
    def test_three_slot_wrap_with_delayed_write_data(self):
        result = simulate_three_slot_case(
            n=5, write_ready_cycle=25, source_ready_cycle=42)
        commands = result["commands"]
        commit_cycles = [cycle for cycle, kind, _ in commands if kind == "commit"]
        reads = [(cycle, address) for cycle, kind, address in commands if kind == "read"]

        self.assertEqual(result["accepted"], [100, 101, 102, 103, 104])
        self.assertEqual(result["delivered"], [100, 101, 102, 103, 104])
        self.assertEqual([address for _, address in reads], [0, 1, 2, 0, 1])
        self.assertEqual(commit_cycles[:3], [25, 26, 27])
        self.assertEqual([cycle for cycle, _ in reads[:3]], [26, 27, 28])
        self.assertTrue(all(cycle >= 26
                            for cycle, kind, _ in commands if kind == "read"))

        for index, (read_cycle, _) in enumerate(reads):
            self.assertGreaterEqual(read_cycle, commit_cycles[index])
            self.assertLessEqual(read_cycle - commit_cycles[index], 2)

        self.assertLessEqual(result["max_occupied"], 3)
        self.assertEqual(result["final_ctrl"], {
            "input": 5,
            "write": 5,
            "read_issue": 5,
            "read_done": 5,
            "occupied": 0,
        })

    def test_immediate_traffic_preserves_order_and_capacity(self):
        result = simulate_three_slot_case(
            n=12, write_ready_cycle=0, source_ready_cycle=-1, cycles=160)
        commands = result["commands"]
        commit_cycles = [cycle for cycle, kind, _ in commands if kind == "commit"]
        read_cycles = [cycle for cycle, kind, _ in commands if kind == "read"]

        self.assertEqual(result["delivered"], list(range(100, 112)))
        self.assertLessEqual(result["max_occupied"], 3)
        self.assertEqual(result["final_ctrl"]["input"], 12)
        self.assertEqual(result["final_ctrl"]["write"], 12)
        self.assertEqual(result["final_ctrl"]["read_issue"], 12)
        self.assertEqual(result["final_ctrl"]["read_done"], 12)
        self.assertEqual(result["final_ctrl"]["occupied"], 0)
        self.assertEqual(len(commit_cycles), 12)
        self.assertEqual(len(read_cycles), 12)
        for commit_cycle, read_cycle in zip(commit_cycles, read_cycles):
            self.assertLessEqual(read_cycle - commit_cycle, 2)


if __name__ == "__main__":
    unittest.main()
