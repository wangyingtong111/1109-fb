import textwrap
from typing import TYPE_CHECKING, Callable, List

from systemrdl.walker import WalkerAction
from systemrdl.node import AddressableNode, MemNode, RegNode

from .forloop_generator import RDLForLoopGenerator
from .utils import SVInt, clog2, get_indexed_path

if TYPE_CHECKING:
    from .exporter import RegblockExporter


def _array_count(node: 'AddressableNode') -> int:
    n = 1
    if node.array_dimensions:
        for dim in node.array_dimensions:
            n *= dim
    return n


def _target_access(node: 'AddressableNode') -> tuple:
    """
    Return (readable, writable) for an external component.

    Memory nodes can constrain their software access. Other external blocks are
    treated as fully accessible, matching the address decoder.
    """
    if isinstance(node, RegNode):
        return node.has_sw_readable, node.has_sw_writable
    if isinstance(node, MemNode):
        return node.is_sw_readable, node.is_sw_writable
    return True, True


class _ExternalTarget:
    def __init__(
        self,
        node: 'AddressableNode',
        base: int,
        count: int,
        readable: bool,
        writable: bool,
    ) -> None:
        self.node = node
        self.base = base
        self.count = count
        self.readable = readable
        self.writable = writable


def _collect_targets(top_node: 'AddressableNode') -> List[_ExternalTarget]:
    targets: List[_ExternalTarget] = []
    next_id = 0

    def visit(node: 'AddressableNode', ancestor_count: int) -> None:
        nonlocal next_id

        for child in node.children():
            if not isinstance(child, AddressableNode):
                continue

            own_count = _array_count(child)

            if child.external:
                count = ancestor_count * own_count
                readable, writable = _target_access(child)
                targets.append(_ExternalTarget(child, next_id, count, readable, writable))
                next_id += count
                continue

            if isinstance(child, RegNode):
                continue

            visit(child, ancestor_count * own_count)

    visit(top_node, 1)
    return targets


class _ExternalTargetLoopGenerator(RDLForLoopGenerator):
    """
    Emit code for every external target instance.

    Array instances are unrolled with RDLForLoopGenerator loops. Each instance
    gets a stable flat target id so arrays are tracked independently.
    """

    def __init__(
        self,
        exp: 'RegblockExporter',
        emit: Callable[['_ExternalTargetLoopGenerator', 'AddressableNode', str], None],
    ) -> None:
        super().__init__()
        self.exp = exp
        self.emit = emit
        self._array_stride_stack: List[int] = []
        self._loop_groups: List[tuple] = []
        self._next_target_id = 0

    def enter_AddressableComponent(self, node: 'AddressableNode') -> WalkerAction:
        if node.array_dimensions:
            start_level = self._loop_level
            variables = [f"i{start_level + i}" for i in range(len(node.array_dimensions))]
            self._loop_groups.append((variables, list(node.array_dimensions)))

        super().enter_AddressableComponent(node)

        if node.array_dimensions:
            assert node.array_stride is not None
            current_stride = node.array_stride
            strides = []
            for dim in reversed(node.array_dimensions):
                strides.append(current_stride)
                current_stride *= dim
            strides.reverse()
            self._array_stride_stack.extend(strides)

        if node.external:
            target_count = self._current_instance_count()
            base = self._next_target_id
            self._next_target_id += target_count
            self.emit(self, node, self._index_expr(base))
            return WalkerAction.SkipDescendants

        return WalkerAction.Continue

    def exit_AddressableComponent(self, node: 'AddressableNode') -> None:
        if node.array_dimensions:
            for _ in node.array_dimensions:
                self._array_stride_stack.pop()
            self._loop_groups.pop()

        super().exit_AddressableComponent(node)

    def _current_instance_count(self) -> int:
        n = 1
        for _, dims in self._loop_groups:
            for dim in dims:
                n *= dim
        return n

    def _index_expr(self, base: int) -> str:
        terms = []
        stride = 1
        for variables, dims in self._loop_groups:
            for variable, dim in zip(variables, dims):
                if stride == 1:
                    terms.append(variable)
                else:
                    terms.append(f"({stride}) * ({variable})")
                stride *= dim

        if not terms:
            return str(base)

        expression = " + ".join(terms)
        if base:
            return f"{base} + ({expression})"
        return expression

    def address_expr(self, node: 'AddressableNode', subword_offset: int = 0) -> str:
        expr_width = self.exp.ds.addr_width
        address = str(SVInt(
            node.raw_absolute_address
            - self.exp.ds.top_node.raw_absolute_address
            + subword_offset,
            expr_width,
        ))
        for i, stride in enumerate(self._array_stride_stack):
            address += f" + ({expr_width})'(i{i}) * {SVInt(stride, expr_width)}"
        return address

    def address_hit_expr(self, node: 'AddressableNode') -> str:
        expr_width = self.exp.ds.addr_width

        if isinstance(node, RegNode):
            accesswidth = node.get_property('accesswidth')
            regwidth = node.get_property('regwidth')
            if regwidth > accesswidth:
                n_subwords = regwidth // accesswidth
                subword_stride = accesswidth // 8
                comparators = [
                    f"(cpuif_addr == {self.address_expr(node, i * subword_stride)})"
                    for i in range(n_subwords)
                ]
                return "(" + " || ".join(comparators) + ")"

            return f"(cpuif_addr == {self.address_expr(node)})"

        addr_lo = self.address_expr(node)
        addr_hi = f"{addr_lo} + {SVInt(node.size - 1, expr_width)}"
        return f"((cpuif_addr >= {addr_lo}) && (cpuif_addr <= {addr_hi}))"


class ExternalAckTracker:
    """
    Generates response tracking for all external components.

    A response is only accepted from a target that has a read/write request
    outstanding. External reads are queued in request order so that multiple
    external components may be accessed concurrently without changing the
    response ordering of the CPU interface.
    """

    def __init__(self, exp: 'RegblockExporter') -> None:
        self.exp = exp
        self.targets = _collect_targets(exp.ds.top_node)
        self.target_count = sum(target.count for target in self.targets)

        rd_mask = 0
        for target in self.targets:
            instance_mask = ((1 << target.count) - 1) << target.base
            if target.readable:
                rd_mask |= instance_mask

        self.rd_mask = rd_mask
        self.rd_target_count = sum(t.count for t in self.targets if t.readable)

        self.id_width = max(1, clog2(max(1, self.target_count)))
        self.queue_depth = max(1, self.rd_target_count)
        self.queue_ptr_width = max(1, clog2(self.queue_depth))
        self.queue_count_width = max(1, clog2(self.queue_depth + 1))

        max_outstanding = getattr(self.exp.cpuif, "max_outstanding", 1)
        internal_pending_max = max_outstanding + self.exp.ds.min_read_latency + 2
        self.internal_pending_width = max(1, clog2(internal_pending_max + 1))

    def _get_targets_implementation(
        self,
        emit: Callable[['_ExternalTargetLoopGenerator', 'AddressableNode', str], None],
    ) -> str:
        generator = _ExternalTargetLoopGenerator(self.exp, emit)
        return generator.get_content(self.exp.ds.top_node) or ""

    def get_stall_logic(self) -> str:
        mask_width = self.target_count
        rd_mask = f"{mask_width}'h{self.rd_mask:x}"

        def emit_hit(generator: _ExternalTargetLoopGenerator, node: 'AddressableNode', idx: str) -> None:
            generator.add_content(
                f"ext_addr_hit_c[{idx}] = {generator.address_hit_expr(node)};"
            )

        hit_impl = textwrap.indent(self._get_targets_implementation(emit_hit), "    ")

        return f"""
// External response tracking
// Each external component instance is an independent target.
localparam int EXT_TARGET_COUNT = {self.target_count};
localparam int EXT_TARGET_ID_WIDTH = {self.id_width};
localparam logic [{mask_width-1}:0] EXT_RD_TARGET_MASK = {rd_mask};

logic [{mask_width-1}:0] ext_addr_hit_c;
logic [{mask_width-1}:0] ext_rd_pending_q;
logic [{mask_width-1}:0] ext_wr_pending_q;
logic ext_rd_busy;
logic ext_wr_busy;
logic ext_rd_hit_idle_any;
logic internal_rd_pending_any;
logic [{self.internal_pending_width-1}:0] internal_rd_pending_q;
logic external_read_stall;
logic external_write_stall;
logic external_pending;

always_comb begin
    ext_addr_hit_c = '0;
{hit_impl}
end

assign ext_rd_busy = |ext_rd_pending_q;
assign ext_wr_busy = |ext_wr_pending_q;
assign ext_rd_hit_idle_any =
    |(ext_addr_hit_c & EXT_RD_TARGET_MASK & ~ext_rd_pending_q);
assign internal_rd_pending_any = |internal_rd_pending_q;

// A read to an idle external target may proceed in parallel with other
// external reads. Everything else waits for the external responses to clear.
assign external_read_stall =
    ext_wr_busy | (ext_rd_busy & ~ext_rd_hit_idle_any);
assign external_pending = ext_rd_busy | ext_wr_busy;
assign external_write_stall = external_pending;
"""

    def get_implementation(self) -> str:
        mask_width = self.target_count
        data_width = self.exp.ds.cpuif_data_width
        addr_width = self.exp.ds.addr_width
        queue_depth = self.queue_depth
        ff_event = self.exp.dereferencer.get_always_ff_event(self.exp.cpuif.reset)
        reset_signal = self.exp.dereferencer.get_resetsignal(self.exp.cpuif.reset)

        def emit_requests(generator: _ExternalTargetLoopGenerator, node: 'AddressableNode', idx: str) -> None:
            path = get_indexed_path(self.exp.ds.top_node, node)
            readable, writable = _target_access(node)

            if readable:
                generator.add_content(
                    f"ext_rd_req_c[{idx}] = decoded_req & ~decoded_req_is_wr & ext_addr_hit_c[{idx}];"
                )
                generator.add_content(
                    f"ext_rd_ack_c[{idx}] = hwif_in.{path}.rd_ack;"
                )

                if isinstance(node, RegNode):
                    width = min(data_width, node.get_property('regwidth'))
                else:
                    width = data_width

                if width < data_width:
                    generator.add_content(
                        f"ext_rd_data_c[{idx}][{width-1}:0] = hwif_in.{path}.rd_data;"
                    )
                else:
                    generator.add_content(
                        f"ext_rd_data_c[{idx}] = hwif_in.{path}.rd_data;"
                    )

            if writable:
                generator.add_content(
                    f"ext_wr_req_c[{idx}] = decoded_req & decoded_req_is_wr & ext_addr_hit_c[{idx}];"
                )
                generator.add_content(
                    f"ext_wr_ack_c[{idx}] = hwif_in.{path}.wr_ack;"
                )

        request_impl = textwrap.indent(self._get_targets_implementation(emit_requests), "    ")

        def emit_diagnostics(generator: _ExternalTargetLoopGenerator, node: 'AddressableNode', idx: str) -> None:
            label = node.get_path().replace('"', '\\"')
            readable, writable = _target_access(node)

            if readable:
                addr_expr = (
                    f"(ext_rd_accept_c[{idx}] ? decoded_addr : ext_rd_addr_q[{idx}])"
                )
                generator.add_content(f"if(ext_rd_ack_c[{idx}]) begin")
                generator.add_content(
                    f"    if(!(ext_rd_pending_q[{idx}] || ext_rd_accept_c[{idx}])) begin"
                )
                generator.add_content(
                    f"        if(ext_rd_recent_q[{idx}]) begin"
                )
                generator.add_content(
                    f"            $warning(\"DUPLICATE_EXT_RD_ACK: response already returned for target {label} (id=%0d)\", {idx});"
                )
                generator.add_content("        end else begin")
                generator.add_content(
                    f"            $warning(\"STALE_EXT_RD_ACK: no accepted read for target {label} (id=%0d)\", {idx});"
                )
                generator.add_content("        end")
                generator.add_content("    end else if(ext_rd_done_q[%s]) begin" % idx)
                generator.add_content(
                    f"        $warning(\"DUPLICATE_EXT_RD_ACK: response already captured for target {label} (id=%0d)\", {idx});"
                )
                generator.add_content("    end else begin")
                generator.add_content(
                    f"        $info(\"EXT_RD_ACK_VALID: target {label} (id=%0d) addr=0x%h data=0x%h\", {idx}, {addr_expr}, ext_rd_data_c[{idx}]);"
                )
                generator.add_content("    end")
                generator.add_content("end")

            if writable:
                generator.add_content(f"if(ext_wr_ack_c[{idx}]) begin")
                generator.add_content(
                    f"    if(!(ext_wr_pending_q[{idx}] || ext_wr_accept_c[{idx}])) begin"
                )
                generator.add_content(
                    f"        if(ext_wr_recent_q[{idx}]) begin"
                )
                generator.add_content(
                    f"            $warning(\"DUPLICATE_EXT_WR_ACK: response already returned for target {label} (id=%0d)\", {idx});"
                )
                generator.add_content("        end else begin")
                generator.add_content(
                    f"            $warning(\"STALE_EXT_WR_ACK: no accepted write for target {label} (id=%0d)\", {idx});"
                )
                generator.add_content("        end")
                generator.add_content("    end else begin")
                generator.add_content(
                    f"        $info(\"EXT_WR_ACK_VALID: target {label} (id=%0d)\", {idx});"
                )
                generator.add_content("    end")
                generator.add_content("end")

        diagnostics_impl = textwrap.indent(self._get_targets_implementation(emit_diagnostics), "    ")

        return f"""
// External response collection and ordering
localparam int EXT_RD_QUEUE_DEPTH = {queue_depth};
localparam int EXT_RD_QUEUE_PTR_WIDTH = {self.queue_ptr_width};
localparam int EXT_RD_QUEUE_COUNT_WIDTH = {self.queue_count_width};
localparam logic [EXT_RD_QUEUE_PTR_WIDTH-1:0] EXT_RD_QUEUE_LAST =
    {self.queue_ptr_width}'d{queue_depth - 1};
localparam logic [EXT_RD_QUEUE_COUNT_WIDTH-1:0] EXT_RD_QUEUE_COUNT_MAX =
    {self.queue_count_width}'d{queue_depth};

logic [{mask_width-1}:0] ext_rd_req_c;
logic [{mask_width-1}:0] ext_rd_ack_c;
logic [{mask_width-1}:0] ext_rd_accept_c;
logic [{mask_width-1}:0] ext_rd_valid_ack_c;
logic [{mask_width-1}:0] ext_rd_store_ack_c;
logic [{mask_width-1}:0] ext_rd_done_q;
logic [{mask_width-1}:0] ext_rd_recent_q;
logic [{mask_width-1}:0] ext_wr_req_c;
logic [{mask_width-1}:0] ext_wr_ack_c;
logic [{mask_width-1}:0] ext_wr_accept_c;
logic [{mask_width-1}:0] ext_wr_valid_ack_c;
logic [{mask_width-1}:0] ext_wr_recent_q;

logic [{mask_width-1}:0][{data_width-1}:0] ext_rd_data_c;
logic [{mask_width-1}:0][{data_width-1}:0] ext_rd_data_q;
logic [{mask_width-1}:0][{addr_width-1}:0] ext_rd_addr_q;

logic [EXT_TARGET_ID_WIDTH-1:0] ext_rd_req_id;
logic [EXT_TARGET_ID_WIDTH-1:0] ext_rd_head_id;
logic [EXT_TARGET_ID_WIDTH-1:0] ext_rd_deliver_id;
logic [EXT_RD_QUEUE_PTR_WIDTH-1:0] ext_rd_q_wptr;
logic [EXT_RD_QUEUE_PTR_WIDTH-1:0] ext_rd_q_rptr;
logic [EXT_RD_QUEUE_COUNT_WIDTH-1:0] ext_rd_q_count;
logic [EXT_TARGET_ID_WIDTH-1:0] ext_rd_q_target[0:EXT_RD_QUEUE_DEPTH-1];

logic ext_rd_q_empty;
logic ext_rd_q_full;
logic ext_rd_head_ready_c;
logic ext_rd_head_done_c;
logic ext_rd_bypass_c;
logic ext_rd_deliver_c;
logic ext_rd_pop_c;
logic ext_rd_push_c;
logic external_rd_ack;
logic [{data_width-1}:0] external_rd_resp_data;
logic external_wr_ack;

always_comb begin
    ext_rd_req_c = '0;
    ext_rd_ack_c = '0;
    ext_rd_data_c = '0;
    ext_wr_req_c = '0;
    ext_wr_ack_c = '0;
{request_impl}
end

always_comb begin
    ext_rd_accept_c = ext_rd_req_c & ~ext_rd_pending_q;
    ext_rd_valid_ack_c =
        ext_rd_ack_c & (ext_rd_pending_q | ext_rd_accept_c) & ~ext_rd_done_q;
    ext_wr_accept_c = ext_wr_req_c & ~ext_wr_pending_q;
    ext_wr_valid_ack_c = ext_wr_ack_c & (ext_wr_pending_q | ext_wr_accept_c);

    ext_rd_req_id = '0;
    for(int i=0; i<EXT_TARGET_COUNT; i++) begin
        if(ext_rd_accept_c[i]) ext_rd_req_id = EXT_TARGET_ID_WIDTH'(i);
    end

    ext_rd_q_empty = (ext_rd_q_count == '0);
    ext_rd_q_full = (ext_rd_q_count == EXT_RD_QUEUE_COUNT_MAX);
    ext_rd_head_id = ext_rd_q_target[ext_rd_q_rptr];

    ext_rd_head_ready_c =
        ~ext_rd_q_empty
        & (ext_rd_done_q[ext_rd_head_id]
           | (ext_rd_valid_ack_c[ext_rd_head_id] & ext_rd_pending_q[ext_rd_head_id]));
    ext_rd_head_done_c = ext_rd_head_ready_c & ~internal_rd_pending_any;
    ext_rd_bypass_c =
        ext_rd_q_empty
        & (|ext_rd_accept_c)
        & ext_rd_valid_ack_c[ext_rd_req_id]
        & ~internal_rd_pending_any;

    ext_rd_deliver_c = ext_rd_head_done_c | ext_rd_bypass_c;
    ext_rd_deliver_id = ext_rd_head_done_c ? ext_rd_head_id : ext_rd_req_id;
    ext_rd_pop_c = ext_rd_head_done_c;
    ext_rd_push_c = (|ext_rd_accept_c) & ~ext_rd_bypass_c & ~ext_rd_q_full;

    ext_rd_store_ack_c = ext_rd_valid_ack_c;
    if(ext_rd_deliver_c) ext_rd_store_ack_c[ext_rd_deliver_id] = '0;

    external_rd_ack = ext_rd_deliver_c;
    external_rd_resp_data =
        ext_rd_head_done_c
            ? (ext_rd_done_q[ext_rd_head_id]
                ? ext_rd_data_q[ext_rd_head_id]
                : ext_rd_data_c[ext_rd_head_id])
            : ext_rd_data_c[ext_rd_req_id];
    external_wr_ack = |ext_wr_valid_ack_c;
end

always_ff {ff_event} begin
    if({reset_signal}) begin
        ext_rd_pending_q <= '0;
        ext_rd_done_q <= '0;
        ext_rd_recent_q <= '0;
        ext_wr_pending_q <= '0;
        ext_wr_recent_q <= '0;
        ext_rd_q_wptr <= '0;
        ext_rd_q_rptr <= '0;
        ext_rd_q_count <= '0;
        internal_rd_pending_q <= '0;
    end else begin
        ext_rd_recent_q <= '0;
        ext_wr_recent_q <= '0;

        internal_rd_pending_q <=
            internal_rd_pending_q
            + {self.internal_pending_width}'(decoded_req & ~decoded_req_is_wr & ~decoded_req_is_external)
            - {self.internal_pending_width}'(readback_done);

        if(ext_rd_pop_c) begin
            ext_rd_pending_q[ext_rd_head_id] <= '0;
            ext_rd_done_q[ext_rd_head_id] <= '0;
        end

        for(int i=0; i<EXT_TARGET_COUNT; i++) begin
            if(ext_rd_valid_ack_c[i]) ext_rd_recent_q[i] <= '1;
            if(ext_rd_store_ack_c[i]) begin
                ext_rd_done_q[i] <= '1;
                ext_rd_data_q[i] <= ext_rd_data_c[i];
            end
        end

        if(ext_rd_push_c) begin
            ext_rd_q_target[ext_rd_q_wptr] <= ext_rd_req_id;
            ext_rd_pending_q[ext_rd_req_id] <= '1;
            ext_rd_addr_q[ext_rd_req_id] <= decoded_addr;
            ext_rd_done_q[ext_rd_req_id] <= ext_rd_ack_c[ext_rd_req_id];
            if(ext_rd_ack_c[ext_rd_req_id]) begin
                ext_rd_data_q[ext_rd_req_id] <= ext_rd_data_c[ext_rd_req_id];
            end
        end

        for(int i=0; i<EXT_TARGET_COUNT; i++) begin
            if(ext_wr_accept_c[i] && !ext_wr_valid_ack_c[i]) begin
                ext_wr_pending_q[i] <= '1;
            end
            if(ext_wr_valid_ack_c[i]) begin
                ext_wr_pending_q[i] <= '0;
                ext_wr_recent_q[i] <= '1;
            end
        end

        ext_rd_q_count <=
            ext_rd_q_count + EXT_RD_QUEUE_COUNT_WIDTH'(ext_rd_push_c)
                            - EXT_RD_QUEUE_COUNT_WIDTH'(ext_rd_pop_c);

        if(ext_rd_push_c) begin
            if(ext_rd_q_wptr == EXT_RD_QUEUE_LAST) ext_rd_q_wptr <= '0;
            else ext_rd_q_wptr <= ext_rd_q_wptr + 1'b1;
        end
        if(ext_rd_pop_c) begin
            if(ext_rd_q_rptr == EXT_RD_QUEUE_LAST) ext_rd_q_rptr <= '0;
            else ext_rd_q_rptr <= ext_rd_q_rptr + 1'b1;
        end

`ifndef SYNTHESIS
{diagnostics_impl}
`endif
    end
end
"""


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


class ExternalReadAckGenerator(RDLForLoopGenerator):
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
            if not isinstance(node, RegNode) or node.has_sw_readable:
                self.add_content(f"rd_ack |= {self.exp.hwif.get_external_rd_ack(node)};")
            return WalkerAction.SkipDescendants

        return WalkerAction.Continue
