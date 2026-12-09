from pathlib import Path
from typing import Any, Dict, List, Optional

from systemrdl.node import FieldNode
from systemrdl.rdltypes import PropertyReference

from ..utils import clog2


class ThresholdEventGenerator:
    """Generate the bounded threshold provenance ledger integration."""

    def __init__(self, exp: Any) -> None:
        self.exp = exp
        ds = exp.ds
        self.requested = bool(getattr(ds, "threshold_event_provenance", False))
        self.depth = int(getattr(ds, "threshold_event_depth", 8))
        self.seq_width = int(getattr(ds, "threshold_event_seq_width", 24))
        self.version_width = int(getattr(ds, "threshold_event_version_width", 16))
        self.drop_width = int(getattr(ds, "threshold_event_drop_width", 16))
        if self.depth < 1:
            raise ValueError("threshold_event_depth must be at least 1")
        if self.seq_width < 1 or self.version_width < 1 or self.drop_width < 1:
            raise ValueError("threshold event identifier widths must be at least 1")

        self.channels: List[Dict[str, Any]] = []
        self.data_width = 1
        if self.requested:
            self._collect_channels()
            self.data_width = max((channel["width"] for channel in self.channels), default=1)
        self.enabled = self.requested and bool(self.channels)

    @property
    def channel_count(self) -> int:
        return len(self.channels)

    @property
    def channel_width(self) -> int:
        return 1 if self.channel_count <= 1 else clog2(self.channel_count)

    @property
    def occupancy_width(self) -> int:
        return clog2(self.depth + 1)

    @property
    def record_width(self) -> int:
        return (
            self.seq_width
            + self.channel_width
            + 2
            + 1
            + 1
            + 3
            + 1
            + 4
            + 2 * self.version_width
            + 4 * self.data_width
        )

    def _walk_fields(self, node: Any, is_root: bool = False):
        if isinstance(node, FieldNode):
            yield node
            return
        if not is_root and getattr(node, "external", False):
            return
        for child in node.children():
            yield from self._walk_fields(child)

    def _resolve_threshold_field(self, value: Any) -> Optional[FieldNode]:
        if isinstance(value, FieldNode):
            return value
        if isinstance(value, PropertyReference) and isinstance(value.node, FieldNode):
            return value.node
        return None

    def _collect_channels(self) -> None:
        for field in self._walk_fields(self.exp.ds.top_node, is_root=True):
            if not field.implements_storage:
                continue
            if not (field.is_up_counter or field.is_down_counter):
                continue

            for property_name, lower in (
                ("incrthreshold", False),
                ("decrthreshold", True),
            ):
                threshold_value = field.get_property(property_name)
                if threshold_value is False:
                    continue

                threshold_field = self._resolve_threshold_field(threshold_value)
                if threshold_field is not None and getattr(
                    getattr(threshold_field, "parent", None), "external", False
                ):
                    # A threshold supplied by an external block has no local
                    # storage or next-state signal to observe in this export.
                    continue
                count_width = int(field.width)
                threshold_width = (
                    int(threshold_field.width)
                    if threshold_field is not None
                    else count_width
                )
                self.channels.append(
                    {
                        "counter": field,
                        "lower": lower,
                        "count_width": count_width,
                        "threshold_width": threshold_width,
                        "width": max(count_width, threshold_width),
                        "threshold_field": threshold_field,
                        "threshold_property": property_name,
                    }
                )

    def port_declaration(self) -> str:
        if not self.enabled:
            return ""

        w = self.data_width
        cw = self.channel_width
        ow = self.occupancy_width
        rw = self.record_width
        sw = self.seq_width
        vw = self.version_width
        dw = self.drop_width

        ports = [
            "input wire tev_ack",
            "input wire tev_overflow_clear",
            f"output wire [{sw-1}:0] tev_head_seq",
            f"output wire [{cw-1}:0] tev_head_channel",
            "output wire [1:0] tev_head_kind",
            "output wire tev_head_lower",
            "output wire tev_head_enter",
            "output wire [2:0] tev_head_motion",
            "output wire tev_head_threshold_up",
            "output wire tev_head_count_cross",
            "output wire tev_head_config_relation",
            "output wire tev_head_wrap",
            "output wire tev_head_saturate",
            f"output wire [{vw-1}:0] tev_head_count_version",
            f"output wire [{vw-1}:0] tev_head_threshold_version",
            f"output wire [{w-1}:0] tev_head_count_old",
            f"output wire [{w-1}:0] tev_head_count_new",
            f"output wire [{w-1}:0] tev_head_threshold_old",
            f"output wire [{w-1}:0] tev_head_threshold_new",
            f"output wire [{rw-1}:0] tev_head_record",
            "output wire tev_pending",
            "output wire tev_full",
            "output wire tev_overflow",
            f"output wire [{ow-1}:0] tev_occupancy",
            f"output wire [{dw-1}:0] tev_dropped_count",
            f"output wire [{sw-1}:0] tev_event_sequence",
        ]
        return ",\n".join(ports)

    def get_ledger_definition(self) -> str:
        template_path = Path(__file__).with_name("threshold_event_ledger.sv")
        return template_path.read_text(encoding="utf-8")

    def _zero_extend(self, expression: str, width: int) -> str:
        if width >= self.data_width:
            if width > self.data_width:
                return f"{expression}[{self.data_width-1}:0]"
            return expression
        padding = self.data_width - width
        return f"{{{padding}'b0, {expression}}}"

    def _direction_expression(self, channel: Dict[str, Any]) -> str:
        counter = channel["counter"]
        field_logic = self.exp.field_logic
        if counter.is_up_counter and counter.is_down_counter:
            incr = field_logic.get_counter_incr_strobe(counter)
            decr = field_logic.get_counter_decr_strobe(counter)
            return f"({incr} && !{decr})"
        if counter.is_down_counter:
            return "1'b0"
        return "1'b1"

    def _wrap_expression(self, channel: Dict[str, Any]) -> str:
        counter = channel["counter"]
        field_logic = self.exp.field_logic
        if channel["lower"]:
            if counter.is_down_counter and not field_logic.counter_decrsaturates(counter):
                return field_logic.get_field_combo_identifier(counter, "underflow")
        else:
            if counter.is_up_counter and not field_logic.counter_incrsaturates(counter):
                return field_logic.get_field_combo_identifier(counter, "overflow")
        return "1'b0"

    def _saturate_expression(self, channel: Dict[str, Any], load_expr: str, next_expr: str) -> str:
        counter = channel["counter"]
        field_logic = self.exp.field_logic
        if channel["lower"] and counter.is_down_counter and field_logic.counter_decrsaturates(counter):
            bound = field_logic.get_counter_decrsaturate_value(counter)
        elif not channel["lower"] and counter.is_up_counter and field_logic.counter_incrsaturates(counter):
            bound = field_logic.get_counter_incrsaturate_value(counter)
        else:
            return "1'b0"
        return f"({load_expr} && ({next_expr} == {bound}))"

    def get_instantiation(self) -> str:
        if not self.enabled or not self.channels:
            return ""

        n = self.channel_count
        w = self.data_width
        flat_width = n * w
        reset_expr = self.exp.dereferencer.get_resetsignal(None)
        lower_mask = 0
        lines = [
            f"    // Threshold provenance ledger: {n} comparator channel(s), depth {self.depth}",
            "    logic tev_reset;",
            f"    logic [{flat_width-1}:0] tev_mon_count_value;",
            f"    logic [{flat_width-1}:0] tev_mon_count_next;",
            f"    logic [{flat_width-1}:0] tev_mon_threshold_value;",
            f"    logic [{flat_width-1}:0] tev_mon_threshold_next;",
            f"    logic [{n-1}:0] tev_mon_count_load;",
            f"    logic [{n-1}:0] tev_mon_threshold_load;",
            f"    logic [{n-1}:0] tev_mon_count_up;",
            f"    logic [{n-1}:0] tev_mon_count_wrap;",
            f"    logic [{n-1}:0] tev_mon_count_saturate;",
            f"    assign tev_reset = {reset_expr};",
        ]

        for index, channel in enumerate(self.channels):
            counter = channel["counter"]
            field_logic = self.exp.field_logic
            count_width = channel["count_width"]
            threshold_width = channel["threshold_width"]
            slot = f"{index*w} +: {w}"

            count_current = field_logic.get_storage_identifier(counter)
            count_next = field_logic.get_field_combo_identifier(counter, "next")
            count_load = field_logic.get_field_combo_identifier(counter, "load_next")

            threshold_field = channel["threshold_field"]
            if threshold_field is not None and threshold_field.implements_storage:
                threshold_current = field_logic.get_storage_identifier(threshold_field)
                threshold_next = field_logic.get_field_combo_identifier(threshold_field, "next")
                threshold_load = field_logic.get_field_combo_identifier(threshold_field, "load_next")
            else:
                if channel["threshold_property"] == "incrthreshold":
                    threshold_literal = field_logic.get_counter_incrthreshold_value(counter)
                else:
                    threshold_literal = field_logic.get_counter_decrthreshold_value(counter)
                threshold_current = str(threshold_literal)
                threshold_next = str(threshold_literal)
                threshold_load = "1'b0"

            lines.extend(
                [
                    f"    assign tev_mon_count_value[{slot}] = {self._zero_extend(count_current, count_width)};",
                    f"    assign tev_mon_count_next[{slot}] = {self._zero_extend(count_next, count_width)};",
                    f"    assign tev_mon_threshold_value[{slot}] = {self._zero_extend(threshold_current, threshold_width)};",
                    f"    assign tev_mon_threshold_next[{slot}] = {self._zero_extend(threshold_next, threshold_width)};",
                    f"    assign tev_mon_count_load[{index}] = {count_load};",
                    f"    assign tev_mon_threshold_load[{index}] = {threshold_load};",
                    f"    assign tev_mon_count_up[{index}] = {self._direction_expression(channel)};",
                    f"    assign tev_mon_count_wrap[{index}] = {self._wrap_expression(channel)};",
                    f"    assign tev_mon_count_saturate[{index}] = "
                    f"{self._saturate_expression(channel, count_load, count_next)};",
                ]
            )
            if channel["lower"]:
                lower_mask |= 1 << index

        lower_literal = f"{n}'b{lower_mask:0{n}b}"
        lines.append(
            f"""    threshold_event_ledger #(
        .CHANNELS({n}),
        .WIDTH({w}),
        .DEPTH({self.depth}),
        .SEQ_WIDTH({self.seq_width}),
        .VERSION_WIDTH({self.version_width}),
        .DROP_WIDTH({self.drop_width}),
        .CHAN_WIDTH({self.channel_width}),
        .LOWER_CHANNEL({lower_literal})
    ) tev_ledger (
        .clk(clk),
        .rst(tev_reset),
        .count_value(tev_mon_count_value),
        .threshold_value(tev_mon_threshold_value),
        .count_next(tev_mon_count_next),
        .threshold_next(tev_mon_threshold_next),
        .count_load(tev_mon_count_load),
        .threshold_load(tev_mon_threshold_load),
        .count_up(tev_mon_count_up),
        .count_wrap(tev_mon_count_wrap),
        .count_saturate(tev_mon_count_saturate),
        .ack(tev_ack),
        .overflow_clear(tev_overflow_clear),
        .head_seq(tev_head_seq),
        .head_channel(tev_head_channel),
        .head_kind(tev_head_kind),
        .head_lower(tev_head_lower),
        .head_enter(tev_head_enter),
        .head_motion(tev_head_motion),
        .head_threshold_up(tev_head_threshold_up),
        .head_count_cross(tev_head_count_cross),
        .head_config_relation(tev_head_config_relation),
        .head_wrap(tev_head_wrap),
        .head_saturate(tev_head_saturate),
        .head_count_version(tev_head_count_version),
        .head_threshold_version(tev_head_threshold_version),
        .head_count_old(tev_head_count_old),
        .head_count_new(tev_head_count_new),
        .head_threshold_old(tev_head_threshold_old),
        .head_threshold_new(tev_head_threshold_new),
        .head_record(tev_head_record),
        .pending(tev_pending),
        .full(tev_full),
        .overflow(tev_overflow),
        .occupancy(tev_occupancy),
        .dropped_count(tev_dropped_count),
        .event_sequence(tev_event_sequence)
    );"""
        )
        return "\n".join(lines)
