from collections import namedtuple


GroupMonitorResult = namedtuple(
    "GroupMonitorResult", ["slot", "group", "identifier", "value"]
)


class LiteScopeGroupMonitorDriver:
    def __init__(self, regs, name, config_csv=None):
        self.regs = regs
        self.name = name
        self.config_csv = config_csv or name + ".csv"
        self.group = 0
        self.slot = 0
        self._bind_registers()

    def _bind_registers(self):
        prefix = self.name + "_"
        for key, register in self.regs.d.items():
            if key.startswith(prefix):
                setattr(self, key[len(prefix):], register)

    def configure_group(self, group):
        self.group = group
        self.mux_value.write(group)

    def configure_group_enable(self, enabled_mask):
        self.group_enable.write(enabled_mask)

    def enable_sampling(self, enabled=True):
        self.enable.write(1 if enabled else 0)

    def select_slot(self, slot):
        self.slot = slot
        self.slot_index.write(slot)

    def read_selected_slot(self):
        if not self.result_valid.read():
            return None
        return GroupMonitorResult(
            slot        = self.slot,
            group       = self.result_group.read(),
            identifier  = self.result_id.read(),
            value       = self.result_data.read(),
        )

    def read_slot(self, slot):
        self.select_slot(slot)
        return self.read_selected_slot()

    def acknowledge_slot(self, slot):
        self.ack.write(slot)

    def read_and_acknowledge_slot(self, slot):
        result = self.read_slot(slot)
        if result is not None:
            self.acknowledge_slot(slot)
        return result

    def valid_slot_mask(self):
        return self.slot_status.read()

    def read_slot_count(self):
        return self.slot_count.read()

    def read_valid_slots(self, acknowledge=False):
        mask = self.valid_slot_mask()
        results = []
        for slot in range(mask.bit_length()):
            if not (mask & (1 << slot)):
                continue
            result = self.read_slot(slot)
            if result is not None:
                results.append(result)
            if acknowledge:
                self.acknowledge_slot(slot)
        return results


GroupedStateMonitorDriver = LiteScopeGroupMonitorDriver
