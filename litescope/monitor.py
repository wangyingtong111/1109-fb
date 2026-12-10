from migen import *
from migen.genlib.cdc import MultiReg
from migen.genlib.coding import PriorityEncoder
from migen.fhdl.structure import _Slice

from litex.gen import LiteXModule
from litex.build.tools import write_to_file
from litex.soc.interconnect.csr import CSR, CSRStatus, CSRStorage

from litescope.core import _Mux, format_signal_groups


class LiteScopeGroupMonitor(LiteXModule):
    def __init__(self, groups, depth=8, slots=None, id_width=32,
                 clock_domain="sys", csr_csv=None):
        if slots is not None:
            depth = slots
        slots = depth
        self.groups       = format_signal_groups(groups, self.expression_to_signal)
        self.slots        = depth
        self.id_width     = id_width
        self.clock_domain = clock_domain
        self.csr_csv      = csr_csv

        group_count = len(self.groups)
        self.group_width = max(1, bits_for(group_count))
        self.slot_width  = max(1, bits_for(slots))
        self.data_width  = max(sum(len(signal) for signal in group)
                               for group in self.groups.values())

        self.mux = _Mux(self.data_width, group_count, clock_domain=clock_domain)
        for group_number, signals in self.groups.items():
            payload = Cat(signals)
            padding = self.data_width - len(payload)
            if padding:
                payload = Cat(payload, Constant(0, padding))
            self.comb += [
                self.mux.sinks[group_number].valid.eq(1),
                self.mux.sinks[group_number].data.eq(payload),
            ]

        self.enable       = CSRStorage(reset=0)
        self.group_enable = CSRStorage(group_count, reset=(1 << group_count) - 1)
        self.slot_index   = CSRStorage(self.slot_width, reset=0)
        self.ack          = CSR(size=self.slot_width)

        self.slot_status  = CSRStatus(slots)
        self.slot_count   = CSRStatus(self.slot_width)
        self.result_valid = CSRStatus(1)
        self.result_group = CSRStatus(self.group_width)
        self.result_id    = CSRStatus(id_width)
        self.result_data  = CSRStatus(self.data_width)

        self.enable_s = enable_s = Signal()
        self.group_enable_s = group_enable_s = Signal(group_count)
        self.specials += [
            MultiReg(self.enable.storage, enable_s, clock_domain, n=2),
            MultiReg(self.group_enable.storage, group_enable_s, clock_domain, n=2),
        ]

        valid_slots = Array(Signal() for _ in range(slots))
        group_slots = Array(Signal(self.group_width) for _ in range(slots))
        id_slots    = Array(Signal(id_width) for _ in range(slots))
        data_slots  = Array(Signal(self.data_width) for _ in range(slots))
        slot_count  = Signal(self.slot_width)
        next_id     = Signal(id_width)

        free_mask = Cat(~valid_slots[index] for index in range(slots))
        encoder = PriorityEncoder(slots)
        self.encoder = encoder
        self.comb += encoder.i.eq(free_mask)
        allocate_slot = encoder.o
        slot_available = ~encoder.n

        selected_group = self.mux.active_group
        group_enabled = Array([group_enable_s[index] for index in range(group_count)])[selected_group]
        admit = enable_s & group_enabled & slot_available

        ack_index = self.ack.wr_data
        ack_in_range = ack_index < slots
        ack_clear = self.ack.wr_stb & ack_in_range & Array(valid_slots)[ack_index]

        sync_domain = getattr(self.sync, clock_domain)
        sync_domain += [
            If(admit,
                Array(valid_slots)[allocate_slot].eq(1),
                Array(group_slots)[allocate_slot].eq(selected_group),
                Array(id_slots)[allocate_slot].eq(next_id),
                Array(data_slots)[allocate_slot].eq(self.mux.source.data),
                next_id.eq(next_id + 1),
            ),
            If(ack_clear,
                Array(valid_slots)[ack_index].eq(0),
            ),
            If(admit & ~ack_clear,
                slot_count.eq(slot_count + 1),
            ),
            If(ack_clear & ~admit,
                slot_count.eq(slot_count - 1),
            ),
        ]

        read_index = self.slot_index.storage
        read_in_range = read_index < slots
        read_slot = Mux(read_in_range, read_index, Constant(0, self.slot_width))
        self.comb += [
            self.slot_status.status.eq(Cat(valid_slots)),
            self.slot_count.status.eq(slot_count),
            self.result_valid.status.eq(Array(valid_slots)[read_slot] & read_in_range),
            self.result_group.status.eq(Array(group_slots)[read_slot]),
            self.result_id.status.eq(Array(id_slots)[read_slot]),
            self.result_data.status.eq(Array(data_slots)[read_slot]),
            self.ack.rd_data.eq(0),
        ]

    def expression_to_signal(self, expression):
        expression = wrap(expression)
        name = "expr"
        if isinstance(expression, _Slice) and isinstance(expression.value, Signal) and expression.value.backtrace:
            base = expression.value.backtrace[-1][0]
            if (expression.stop - expression.start) == 1:
                name = f"{base}_{expression.start}"
            else:
                name = f"{base}_{expression.stop - 1}_{expression.start}"
        signal = Signal(len(expression), name=name)
        self.comb += signal.eq(expression)
        return signal

    def export_csv(self, vns, filename):
        def format_line(*args):
            return ",".join(args) + "\n"

        result = format_line("config", "None", "data_width", str(self.data_width))
        result += format_line("config", "None", "slots", str(self.slots))
        result += format_line("config", "None", "id_width", str(self.id_width))
        result += format_line("config", "None", "clock_domain", self.clock_domain)
        for group_number, signals in self.groups.items():
            for signal in signals:
                name = vns.get_name(signal)
                result += format_line("signal", str(group_number), name, str(len(signal)))
                for value, label in sorted(getattr(signal, "_enumeration", {}).items()):
                    result += format_line("enum", str(group_number), name, str(value), str(label))
        write_to_file(filename, result)

    def do_exit(self, vns):
        if self.csr_csv is not None:
            self.export_csv(vns, self.csr_csv)


GroupedStateMonitor = LiteScopeGroupMonitor
GroupMonitor = LiteScopeGroupMonitor
GroupStateMonitor = LiteScopeGroupMonitor
GroupedSignalMonitor = LiteScopeGroupMonitor
GroupedResultMonitor = LiteScopeGroupMonitor
