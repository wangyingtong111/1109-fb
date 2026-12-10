import unittest

from collections import namedtuple

from migen import *

from litex.soc.interconnect import csr_bus

from litescope import LiteScopeGroupMonitor
from litescope.software.driver.monitor import LiteScopeGroupMonitorDriver


SlotEntry = namedtuple("SlotEntry", ["slot", "valid", "group", "identifier", "value"])


def read_entry(monitor, slot):
    yield from monitor.slot_index.write(slot)
    valid = yield from monitor.result_valid.read()
    group = yield from monitor.result_group.read()
    identifier = yield from monitor.result_id.read()
    value = yield from monitor.result_data.read()
    return SlotEntry(slot, valid, group, identifier, value)


class _TwoCounterDUT(Module):
    def __init__(self, slots=4, id_width=8):
        self.left = Signal(8, reset=0x10)
        self.right = Signal(8, reset=0xA0)
        self.sync += [
            self.left.eq(self.left + 1),
            self.right.eq(self.right + 3),
        ]
        self.submodules.monitor = LiteScopeGroupMonitor(
            {0: [self.left], 1: [self.right]},
            slots=slots,
            id_width=id_width,
            csr_csv=None,
        )


class _SameValueDUT(Module):
    def __init__(self):
        self.left = Signal(8, reset=0x55)
        self.right = Signal(8, reset=0x55)
        self.submodules.monitor = LiteScopeGroupMonitor(
            {0: [self.left], 1: [self.right]},
            slots=2,
            id_width=8,
            csr_csv=None,
        )


class _DisabledGroupDUT(Module):
    def __init__(self):
        self.left = Signal(8, reset=0x11)
        self.right = Signal(8, reset=0x22)
        self.submodules.monitor = LiteScopeGroupMonitor(
            {0: [self.left], 1: [self.right]},
            slots=4,
            id_width=8,
            csr_csv=None,
        )


class _CSRBusDUT(Module):
    def __init__(self):
        self.left = Signal(8, reset=0x33)
        self.right = Signal(8, reset=0x44)
        self.submodules.monitor = LiteScopeGroupMonitor(
            {0: [self.left], 1: [self.right]},
            slots=2,
            id_width=8,
            csr_csv=None,
        )
        self.bus = csr_bus.Interface(data_width=32, address_width=14)
        self.submodules.bank = csr_bus.CSRBank(
            self.monitor.get_csrs(), address=0, bus=self.bus
        )


def _csr_address(dut, name):
    return next(index for index, csr in enumerate(dut.bank.simple_csrs) if csr.name == name)


def _bus_write(dut, name, value):
    yield from dut.bus.write(_csr_address(dut, name), value)


def _bus_read(dut, name):
    address = _csr_address(dut, name)
    yield dut.bus.adr.eq(address)
    yield dut.bus.re.eq(1)
    yield
    yield dut.bus.re.eq(0)
    yield
    return (yield dut.bus.dat_r)


def _bus_read_result(dut):
    valid = yield from _bus_read(dut, "result_valid")
    group = yield from _bus_read(dut, "result_group")
    identifier = yield from _bus_read(dut, "result_id")
    value = yield from _bus_read(dut, "result_data")
    return valid, group, identifier, value


class TestGroupMonitorSimulation(unittest.TestCase):
    def test_late_entries_keep_their_own_group(self):
        observations = {}

        def generator(dut):
            monitor = dut.monitor
            yield from monitor.mux.value.write(0)
            yield from monitor.group_enable.write(0b11)
            yield from monitor.enable.write(1)
            for _ in range(12):
                yield

            before = []
            for slot in range(4):
                entry = yield from read_entry(monitor, slot)
                before.append(entry)
            observations["before"] = before

            # Changing another group's enable configuration must not invalidate published slots.
            yield from monitor.group_enable.write(0b10)
            for _ in range(4):
                yield
            config_check = yield from read_entry(monitor, 1)
            observations["config_check"] = config_check
            yield from monitor.group_enable.write(0b11)

            yield from monitor.mux.value.write(1)
            for _ in range(4):
                yield

            # Acknowledging only slot 0 frees that position for a later, correctly tagged round.
            yield from monitor.ack.write(0)
            for _ in range(6):
                yield
            yield from monitor.enable.write(0)
            for _ in range(4):
                yield

            after = []
            for slot in range(4):
                entry = yield from read_entry(monitor, slot)
                after.append(entry)
            observations["after"] = after
            observations["status"] = yield from monitor.slot_status.read()
            observations["count"] = yield from monitor.slot_count.read()

            # A second, targeted acknowledgement changes only the selected slot.
            yield from monitor.ack.write(1)
            for _ in range(3):
                yield
            observations["slot1_acked"] = yield from read_entry(monitor, 1)
            observations["slot2_unchanged"] = yield from read_entry(monitor, 2)
            observations["slot3_unchanged"] = yield from read_entry(monitor, 3)

        dut = _TwoCounterDUT()
        run_simulation(dut, {"sys": [generator(dut)]}, {"sys": 10}, vcd_name=None)

        before = observations["before"]
        self.assertEqual([entry.group for entry in before], [0, 0, 0, 0])
        self.assertEqual([entry.identifier for entry in before], [0, 1, 2, 3])
        self.assertTrue(all(entry.valid == 1 for entry in before))
        before_values = [entry.value for entry in before]

        config_check = observations["config_check"]
        self.assertEqual(config_check.valid, 1)
        self.assertEqual(config_check.group, 0)
        self.assertEqual(config_check.identifier, before[1].identifier)
        self.assertEqual(config_check.value, before[1].value)

        after = observations["after"]
        self.assertEqual(after[0].slot, 0)
        self.assertEqual(after[0].valid, 1)
        self.assertEqual(after[0].group, 1)
        self.assertEqual(after[0].identifier, 4)
        self.assertEqual([entry.group for entry in after[1:]], [0, 0, 0])
        self.assertEqual([entry.identifier for entry in after[1:]], [1, 2, 3])
        self.assertEqual([entry.value for entry in after[1:]], before_values[1:])
        self.assertNotEqual(after[0].value, after[1].value)

        self.assertEqual(observations["status"], 0b1111)
        self.assertEqual(observations["count"], 4)

        self.assertEqual(observations["slot1_acked"].valid, 0)
        slot2 = observations["slot2_unchanged"]
        slot3 = observations["slot3_unchanged"]
        self.assertEqual((slot2.valid, slot2.group, slot2.identifier, slot2.value),
                         (1, 0, 2, before_values[2]))
        self.assertEqual((slot3.valid, slot3.group, slot3.identifier, slot3.value),
                         (1, 0, 3, before_values[3]))

    def test_equal_values_have_independent_group_positions(self):
        observations = {}

        def generator(dut):
            monitor = dut.monitor
            yield from monitor.mux.value.write(0)
            yield from monitor.enable.write(1)
            for _ in range(8):
                yield
            observations["left_slots"] = [
                (yield from read_entry(monitor, 0)),
                (yield from read_entry(monitor, 1)),
            ]

            yield from monitor.mux.value.write(1)
            for _ in range(4):
                yield
            yield from monitor.ack.write(0)
            for _ in range(6):
                yield
            yield from monitor.enable.write(0)
            for _ in range(3):
                yield

            observations["slot0"] = yield from read_entry(monitor, 0)
            observations["slot1"] = yield from read_entry(monitor, 1)

        dut = _SameValueDUT()
        run_simulation(dut, {"sys": [generator(dut)]}, {"sys": 10}, vcd_name=None)

        left_slots = observations["left_slots"]
        self.assertEqual(
            [(entry.group, entry.identifier, entry.value) for entry in left_slots],
            [(0, 0, 0x55), (0, 1, 0x55)],
        )
        self.assertEqual(
            (observations["slot0"].valid, observations["slot0"].group,
             observations["slot0"].identifier, observations["slot0"].value),
            (1, 1, 2, 0x55),
        )
        self.assertEqual(
            (observations["slot1"].valid, observations["slot1"].group,
             observations["slot1"].identifier, observations["slot1"].value),
            (1, 0, 1, 0x55),
        )

    def test_disabled_group_has_no_observation(self):
        observations = {}

        def generator(dut):
            monitor = dut.monitor
            yield from monitor.mux.value.write(0)
            yield from monitor.enable.write(1)
            for _ in range(8):
                yield
            yield from monitor.enable.write(0)
            for _ in range(4):
                yield
            for slot in range(4):
                yield from monitor.ack.write(slot)
                for _ in range(2):
                    yield

            yield from monitor.group_enable.write(0b01)
            yield from monitor.mux.value.write(1)
            for _ in range(6):
                yield
            yield from monitor.enable.write(1)
            for _ in range(10):
                yield
            observations["disabled_status"] = yield from monitor.slot_status.read()
            observations["disabled_count"] = yield from monitor.slot_count.read()

            yield from monitor.group_enable.write(0b11)
            for _ in range(6):
                yield
            for _ in range(10):
                yield
            observations["enabled_status"] = yield from monitor.slot_status.read()
            observations["enabled_count"] = yield from monitor.slot_count.read()
            observations["slot0"] = yield from read_entry(monitor, 0)

        dut = _DisabledGroupDUT()
        run_simulation(dut, {"sys": [generator(dut)]}, {"sys": 10}, vcd_name=None)

        self.assertEqual(observations["disabled_status"], 0)
        self.assertEqual(observations["disabled_count"], 0)
        self.assertEqual(observations["enabled_status"], 0b1111)
        self.assertEqual(observations["enabled_count"], 4)
        slot0 = observations["slot0"]
        self.assertEqual((slot0.valid, slot0.group, slot0.identifier, slot0.value),
                         (1, 1, 4, 0x22))

    def test_continuous_input_uses_every_available_cycle_and_reads_are_free(self):
        observations = {}

        def generator(dut):
            monitor = dut.monitor
            yield from monitor.mux.value.write(0)
            yield from monitor.enable.write(1)
            for _ in range(24):
                yield

            observations["count_before_reads"] = yield from monitor.slot_count.read()
            observations["ids"] = []
            for slot in range(16):
                entry = yield from read_entry(monitor, slot)
                observations["ids"].append(entry.identifier)
            observations["count_after_reads"] = yield from monitor.slot_count.read()

            for _ in range(4):
                yield from monitor.result_data.read()
                yield from monitor.result_valid.read()
            observations["count_after_polls"] = yield from monitor.slot_count.read()
            observations["status"] = yield from monitor.slot_status.read()

        dut = _TwoCounterDUT(slots=16, id_width=16)
        run_simulation(dut, {"sys": [generator(dut)]}, {"sys": 10}, vcd_name=None)

        self.assertEqual(observations["count_before_reads"], 16)
        self.assertEqual(observations["ids"], list(range(16)))
        self.assertEqual(observations["count_after_reads"], 16)
        self.assertEqual(observations["count_after_polls"], 16)
        self.assertEqual(observations["status"], 0xffff)


class TestGroupMonitorCSRBus(unittest.TestCase):
    def test_csr_bus_keeps_group_identity_and_per_slot_ack(self):
        observations = {}

        def generator(dut):
            yield from _bus_write(dut, "mux_value", 0)
            yield from _bus_write(dut, "group_enable", 0b11)
            yield from _bus_write(dut, "enable", 1)
            for _ in range(12):
                yield

            observations["status_before"] = yield from _bus_read(dut, "slot_status")
            observations["count_before"] = yield from _bus_read(dut, "slot_count")
            yield from _bus_write(dut, "slot_index", 0)
            observations["slot0_before"] = yield from _bus_read_result(dut)

            yield from _bus_write(dut, "mux_value", 1)
            for _ in range(6):
                yield
            yield from _bus_write(dut, "ack", 0)
            for _ in range(6):
                yield
            yield from _bus_write(dut, "enable", 0)
            for _ in range(4):
                yield

            yield from _bus_write(dut, "slot_index", 0)
            observations["slot0_after"] = yield from _bus_read_result(dut)
            yield from _bus_write(dut, "slot_index", 1)
            observations["slot1_after"] = yield from _bus_read_result(dut)

        dut = _CSRBusDUT()
        run_simulation(dut, {"sys": [generator(dut)]}, {"sys": 10}, vcd_name=None)

        self.assertEqual(observations["status_before"], 0b11)
        self.assertEqual(observations["count_before"], 2)
        self.assertEqual(observations["slot0_before"], (1, 0, 0, 0x33))
        self.assertEqual(observations["slot0_after"], (1, 1, 2, 0x44))
        self.assertEqual(observations["slot1_after"], (1, 0, 1, 0x33))


class _FakeRegister:
    def __init__(self, value=0):
        self.value = value
        self.writes = []

    def write(self, value):
        self.value = value
        self.writes.append(value)

    def read(self):
        return self.value


class _FakeRegs:
    def __init__(self, name, registers):
        self.d = {f"{name}_{key}": register for key, register in registers.items()}


class TestGroupMonitorDriver(unittest.TestCase):
    def test_driver_selects_reads_and_acknowledges_one_slot(self):
        registers = {
            "mux_value":    _FakeRegister(),
            "enable":       _FakeRegister(),
            "group_enable": _FakeRegister(0b11),
            "slot_index":   _FakeRegister(),
            "ack":          _FakeRegister(),
            "slot_status":  _FakeRegister(0b00000101),
            "slot_count":   _FakeRegister(2),
            "result_valid": _FakeRegister(1),
            "result_group": _FakeRegister(1),
            "result_id":    _FakeRegister(7),
            "result_data":  _FakeRegister(0x55),
        }
        driver = LiteScopeGroupMonitorDriver(_FakeRegs("monitor", registers), "monitor")

        driver.configure_group(1)
        driver.enable_sampling(True)
        driver.configure_group_enable(0b10)
        result = driver.read_slot(2)
        driver.acknowledge_slot(2)

        self.assertEqual(registers["mux_value"].writes, [1])
        self.assertEqual(registers["enable"].writes, [1])
        self.assertEqual(registers["group_enable"].writes, [0b10])
        self.assertEqual(registers["slot_index"].writes, [2])
        self.assertEqual(registers["ack"].writes, [2])
        self.assertEqual(result.slot, 2)
        self.assertEqual(result.group, 1)
        self.assertEqual(result.identifier, 7)
        self.assertEqual(result.value, 0x55)
        self.assertEqual(driver.valid_slot_mask(), 0b101)
        self.assertEqual(driver.read_slot_count(), 2)


if __name__ == "__main__":
    unittest.main()
