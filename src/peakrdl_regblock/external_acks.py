from typing import TYPE_CHECKING, List, Optional
import textwrap

from systemrdl.walker import RDLListener, RDLWalker, WalkerAction
from systemrdl.node import RegNode

from .forloop_generator import RDLForLoopGenerator
from .utils import clog2, get_indexed_path

if TYPE_CHECKING:
    from .exporter import RegblockExporter
    from systemrdl.node import AddressableNode


class ExternalWriteAckGenerator(RDLForLoopGenerator):
    def __init__(self, exp: 'RegblockExporter') -> None:
        super().__init__()
        self.exp = exp

    def get_implementation(self) -> str:
        content = self.get_content(self.exp.ds.top_node)
        if content is None:
            return ""
        return content

    def enter_AddressableComponent(self, node: 'AddressableNode') -> WalkerAction:
        super().enter_AddressableComponent(node)

        if node.external:
            if not isinstance(node, RegNode) or node.has_sw_writable:
                self.add_content(f"wr_ack |= {self.exp.hwif.get_external_wr_ack(node)};")
            return WalkerAction.SkipDescendants

        return WalkerAction.Continue


class _ReadTarget:
    def __init__(self, exp: 'RegblockExporter', node: 'AddressableNode', base: int) -> None:
        self.exp = exp
        self.node = node
        self.base = base
        self.dimensions = [int(dim) for dim in (node.array_dimensions or [])]
        self.leaf_count = 1
        for dimension in self.dimensions:
            self.leaf_count *= dimension

        self.path = get_indexed_path(exp.ds.top_node, node)
        self.data_width = exp.ds.cpuif_data_width
        if isinstance(node, RegNode):
            self.data_width = min(self.data_width, int(node.get_property('regwidth')))

    def _index_expression(self) -> Optional[str]:
        if not self.dimensions:
            return None

        terms = []
        for level, dimension in enumerate(self.dimensions):
            if level + 1 < len(self.dimensions):
                stride = '*'.join(str(dim) for dim in self.dimensions[level + 1:])
                terms.append(f"i{level}*{stride}")
            else:
                terms.append(f"i{level}")
        return " + ".join(terms)

    def _wrap_loops(self, body: str) -> str:
        if not self.dimensions:
            return body

        def wrap(level: int, inner_body: str) -> str:
            if level == len(self.dimensions):
                return inner_body

            iterator = f"i{level}"
            dimension = self.dimensions[level]
            wrapped = wrap(level + 1, inner_body)
            return (
                f"for(int {iterator}=0; {iterator}<{dimension}; {iterator}++) begin\n"
                f"{textwrap.indent(wrapped, '    ')}\n"
                "end"
            )

        return wrap(0, body)

    @property
    def target_index(self) -> str:
        index = self._index_expression()
        if index is None:
            return str(self.base)
        return f"({self.base} + {index})"

    def raw_assignment_block(self, data_width: int) -> str:
        index = self.target_index
        ack_path = f"hwif_in.{self.path}.rd_ack"
        data_path = f"hwif_in.{self.path}.rd_data"
        body = (
            f"ext_rd_ack_raw[{index}] = {ack_path};\n"
            f"ext_rd_data_raw[{index} * {data_width} +: {self.data_width}] = {data_path};"
        )
        return self._wrap_loops(body)

    def accept_assignment_block(self) -> str:
        index = self.target_index
        strobe = f"decoded_reg_strb.{self.path}"
        body = f"ext_rd_accept[{index}] = ( |({strobe})) & (~decoded_req_is_wr);"
        return self._wrap_loops(body)


class _ReadTargetCollector(RDLListener):
    def __init__(self, exp: 'RegblockExporter') -> None:
        self.exp = exp
        self.targets: List[_ReadTarget] = []
        self.next_base = 0

    def enter_AddressableComponent(self, node: 'AddressableNode') -> Optional[WalkerAction]:
        if not node.external:
            return WalkerAction.Continue

        if isinstance(node, RegNode) and not node.has_sw_readable:
            return WalkerAction.SkipDescendants

        target = _ReadTarget(self.exp, node, self.next_base)
        self.targets.append(target)
        self.next_base += target.leaf_count
        return WalkerAction.SkipDescendants


class ExternalReadAckGenerator(RDLForLoopGenerator):
    # A small fixed table is enough to keep two delegated reads independent
    # while preserving the original single CPU read response ordering path.
    SLOT_COUNT = 2

    def __init__(self, exp: 'RegblockExporter') -> None:
        super().__init__()
        self.exp = exp
        self._targets: Optional[List[_ReadTarget]] = None

    def get_implementation(self) -> str:
        content = self.get_content(self.exp.ds.top_node)
        if content is None:
            return ""
        return content

    def collect_targets(self) -> List[_ReadTarget]:
        if self._targets is None:
            collector = _ReadTargetCollector(self.exp)
            walker = RDLWalker()
            walker.walk(self.exp.ds.top_node, collector, skip_top=True)
            self._targets = collector.targets
        return self._targets

    @property
    def has_targets(self) -> bool:
        return bool(self.collect_targets())

    def _slot_declarations(self) -> str:
        lines = []
        for slot in range(self.SLOT_COUNT):
            lines.extend([
                f"    logic [EXT_RD_TID_WIDTH-1:0] ext_rd_slot_target_{slot};",
                f"    logic [EXT_RD_ADDR_WIDTH-1:0] ext_rd_slot_addr_{slot};",
                f"    logic [EXT_RD_DATA_WIDTH-1:0] ext_rd_slot_data_{slot};",
                f"    logic ext_rd_slot_busy_{slot};",
                f"    logic ext_rd_slot_done_{slot};",
                f"    logic ext_rd_ack_match_{slot};",
                f"    logic ext_rd_pending_sel_{slot};",
                f"    logic ext_rd_immediate_sel_{slot};",
                f"    logic ext_rd_pop_sel_{slot};",
                f"    logic ext_rd_alloc_{slot};",
            ])
        return "\n".join(lines)

    def _slot_arbitration(self, reset_signal: str) -> str:
        lines = []
        for slot in range(self.SLOT_COUNT):
            prior_pending = " | ".join(
                f"ext_rd_pending_sel_{prior}" for prior in range(slot)
            )
            prior_immediate = " | ".join(
                f"ext_rd_immediate_sel_{prior}" for prior in range(slot)
            )
            prior_alloc = " | ".join(
                f"ext_rd_alloc_{prior}" for prior in range(slot)
            )
            pending_priority = f" && !({prior_pending})" if prior_pending else ""
            lines.append(
                f"    assign ext_rd_ack_match_{slot} = ext_rd_slot_busy_{slot} "
                f"&& !ext_rd_slot_done_{slot} "
                f"&& ext_rd_ack_raw[ext_rd_slot_target_{slot}];"
            )
            lines.append(
                f"    assign ext_rd_pending_sel_{slot} = ext_rd_slot_busy_{slot} "
                f"&& ext_rd_slot_done_{slot}{pending_priority};"
            )
            if slot == 0:
                immediate_condition = f"ext_rd_ack_match_{slot}"
            else:
                immediate_condition = (
                    f"ext_rd_ack_match_{slot} && !({prior_immediate})"
                )
            lines.append(
                f"    assign ext_rd_immediate_sel_{slot} = "
                f"!({ ' | '.join(f'ext_rd_pending_sel_{q}' for q in range(self.SLOT_COUNT)) }) "
                f"&& {immediate_condition};"
            )
            lines.append(
                f"    assign ext_rd_pop_sel_{slot} = "
                f"ext_rd_pending_sel_{slot} | ext_rd_immediate_sel_{slot};"
            )
            alloc_priority = f" && !({prior_alloc})" if prior_alloc else ""
            lines.append(
                f"    assign ext_rd_alloc_{slot} = (|ext_rd_accept) "
                f"&& (!ext_rd_slot_busy_{slot} || ext_rd_pop_sel_{slot})"
                f"{alloc_priority};"
            )
        lines.append(
            f"    assign ext_rd_response_valid_c = !({reset_signal}) && ("
            + " | ".join(f"ext_rd_pop_sel_{slot}" for slot in range(self.SLOT_COUNT))
            + ");"
        )
        stall_terms = [
            f"(ext_rd_slot_busy_{slot} && !ext_rd_pop_sel_{slot})"
            for slot in range(self.SLOT_COUNT)
        ]
        lines.append("    assign external_read_stall = " + " && ".join(stall_terms) + ";")
        active_terms = [f"ext_rd_slot_busy_{slot}" for slot in range(self.SLOT_COUNT)]
        lines.append(
            "    assign external_read_active = " + " || ".join(active_terms) + ";"
        )
        return "\n".join(lines)

    def _output_mux(self) -> str:
        branches = []
        for slot in range(self.SLOT_COUNT):
            branches.append(f"        if(ext_rd_pending_sel_{slot}) begin")
            branches.append(f"            ext_rd_owner_data_c = ext_rd_slot_data_{slot};")
            branches.append(f"            ext_rd_owner_addr_c = ext_rd_slot_addr_{slot};")
            branches.append(f"            ext_rd_owner_target_c = ext_rd_slot_target_{slot};")
            branches.append("        end")
        for slot in range(self.SLOT_COUNT):
            branches.append(f"        else if(ext_rd_immediate_sel_{slot}) begin")
            branches.append(f"            ext_rd_owner_target_c = ext_rd_slot_target_{slot};")
            branches.append(f"            ext_rd_owner_addr_c = ext_rd_slot_addr_{slot};")
            branches.append(
                "            ext_rd_owner_data_c = ext_rd_data_raw["
                f"ext_rd_slot_target_{slot} * EXT_RD_DATA_WIDTH +: EXT_RD_DATA_WIDTH];"
            )
            branches.append("        end")
        return "\n".join(branches)

    def _slot_sequential(self, reset_signal: str, reset_event: str) -> str:
        blocks = []
        for slot in range(self.SLOT_COUNT):
            blocks.append(f"""
    always_ff {reset_event} begin
        if({reset_signal}) begin
            ext_rd_slot_target_{slot} <= '0;
            ext_rd_slot_addr_{slot} <= '0;
            ext_rd_slot_data_{slot} <= '0;
            ext_rd_slot_busy_{slot} <= '0;
            ext_rd_slot_done_{slot} <= '0;
        end else if(ext_rd_alloc_{slot}) begin
            ext_rd_slot_busy_{slot} <= 1'b1;
            ext_rd_slot_done_{slot} <= 1'b0;
            ext_rd_slot_target_{slot} <= ext_rd_accept_tid;
            ext_rd_slot_addr_{slot} <= decoded_addr;
        end else if(ext_rd_pop_sel_{slot}) begin
            ext_rd_slot_busy_{slot} <= 1'b0;
            ext_rd_slot_done_{slot} <= 1'b0;
        end else if(ext_rd_ack_match_{slot}) begin
            ext_rd_slot_done_{slot} <= 1'b1;
            ext_rd_slot_data_{slot} <= ext_rd_data_raw[
                ext_rd_slot_target_{slot} * EXT_RD_DATA_WIDTH +: EXT_RD_DATA_WIDTH
            ];
        end
    end""")
        return "\n".join(blocks)

    def get_tracker_implementation(self) -> str:
        targets = self.collect_targets()
        if not targets:
            return ""

        target_count = sum(target.leaf_count for target in targets)
        address_width = self.exp.ds.addr_width
        data_width = self.exp.ds.cpuif_data_width
        target_id_width = max(1, clog2(target_count))
        reset_signal = self.exp.dereferencer.get_resetsignal(self.exp.cpuif.reset)
        reset_event = self.exp.dereferencer.get_always_ff_event(self.exp.cpuif.reset)

        raw_assignments = "\n".join(
            target.raw_assignment_block(data_width) for target in targets
        )
        accept_assignments = "\n".join(
            target.accept_assignment_block() for target in targets
        )
        slot_declarations = self._slot_declarations()
        slot_arbitration = self._slot_arbitration(reset_signal)
        output_mux = self._output_mux()
        slot_sequential = self._slot_sequential(reset_signal, reset_event)

        return f"""
    //----------------------------------------------------------------------
    // External read response ownership tracker
    //
    // Accepted reads are placed in a fixed two-entry table.  Responses are
    // matched to the table entry that was actually admitted, including its
    // target and address.  An unmatched ack is an orphan, late, or duplicate
    // event and only drives ext_rd_invalid_ack diagnostics.
    //----------------------------------------------------------------------
    localparam int EXT_RD_TARGET_COUNT = {target_count};
    localparam int EXT_RD_ADDR_WIDTH = {address_width};
    localparam int EXT_RD_DATA_WIDTH = {data_width};
    localparam int EXT_RD_TID_WIDTH = {target_id_width};
    localparam int EXT_RD_SLOTS = {self.SLOT_COUNT};

    logic [EXT_RD_TARGET_COUNT-1:0] ext_rd_ack_raw;
    logic [EXT_RD_TARGET_COUNT*EXT_RD_DATA_WIDTH-1:0] ext_rd_data_raw;
    logic [EXT_RD_TARGET_COUNT-1:0] ext_rd_accept;
    logic [EXT_RD_TARGET_COUNT-1:0] ext_rd_invalid_ack;
    logic [EXT_RD_TID_WIDTH-1:0] ext_rd_accept_tid;
    logic ext_rd_response_valid_c;
    logic [EXT_RD_DATA_WIDTH-1:0] ext_rd_owner_data_c;
    logic [EXT_RD_ADDR_WIDTH-1:0] ext_rd_owner_addr_c;
    logic [EXT_RD_TID_WIDTH-1:0] ext_rd_owner_target_c;

{slot_declarations}

    always_comb begin
        ext_rd_ack_raw = '0;
        ext_rd_data_raw = '0;
{textwrap.indent(raw_assignments, '        ')}
    end

    always_comb begin
        ext_rd_accept = '0;
{textwrap.indent(accept_assignments, '        ')}
    end

    always_comb begin
        ext_rd_accept_tid = '0;
        for(int t=0; t<EXT_RD_TARGET_COUNT; t++) begin
            if(ext_rd_accept[t]) ext_rd_accept_tid = t[EXT_RD_TID_WIDTH-1:0];
        end
    end

{slot_arbitration}

    always_comb begin
        ext_rd_owner_data_c = '0;
        ext_rd_owner_addr_c = '0;
        ext_rd_owner_target_c = '0;
        if(!({reset_signal})) begin
{output_mux}
        end
    end

    always_comb begin
        ext_rd_invalid_ack = '0;
        for(int t=0; t<EXT_RD_TARGET_COUNT; t++) begin
            if(ext_rd_ack_raw[t]) begin
                ext_rd_invalid_ack[t] = 1'b1;
                if((ext_rd_ack_match_0 && (ext_rd_slot_target_0 == t[EXT_RD_TID_WIDTH-1:0])) ||
                   (ext_rd_ack_match_1 && (ext_rd_slot_target_1 == t[EXT_RD_TID_WIDTH-1:0]))) begin
                    ext_rd_invalid_ack[t] = 1'b0;
                end
            end
        end
    end

{slot_sequential}

`ifndef SYNTHESIS
    always @(posedge clk) begin
        if(!({reset_signal}) && (|ext_rd_invalid_ack)) begin
            $display("EXT_RD_OWNER_DIAG time=%0t invalid_target_mask=%b",
                     $time, ext_rd_invalid_ack);
        end
    end
`endif
"""
