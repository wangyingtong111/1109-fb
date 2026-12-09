import re
from typing import TYPE_CHECKING, List

from systemrdl.node import AddrmapNode, RegNode, SignalNode
from systemrdl.walker import RDLListener, RDLWalker

from .storage_generator import RBufStorageStructGenerator
from .implementation_generator import RBufLogicGenerator
from ..utils import get_indexed_path
from ..sv_int import SVInt

if TYPE_CHECKING:
    from ..exporter import RegblockExporter


class ReadBuffering:
    def __init__(self, exp:'RegblockExporter'):
        self.exp = exp

    @property
    def top_node(self) -> 'AddrmapNode':
        return self.exp.ds.top_node

    def get_storage_struct(self) -> str:
        struct_gen = RBufStorageStructGenerator(self)
        s = struct_gen.get_struct(self.top_node, "rbuf_storage_t")
        if s is None:
            # All buffered reads use the two-slot lease storage emitted by
            # the implementation generator.
            return ""
        return s + "\nrbuf_storage_t rbuf_storage;"

    def get_implementation(self) -> str:
        gen = RBufLogicGenerator(self)
        s = gen.get_content(self.top_node)
        assert s is not None
        return s

    def get_trigger(self, node: RegNode) -> str:
        trigger = node.get_property('rbuffer_trigger')

        if isinstance(trigger, RegNode):
            # Trigger is a register.
            # trigger when lowermost address of the register is written
            regwidth = trigger.get_property('regwidth')
            accesswidth = trigger.get_property('accesswidth')
            strb_prefix = self.exp.dereferencer.get_access_strobe(trigger, reduce_substrobes=False)

            if accesswidth < regwidth:
                return f"{strb_prefix}[0] && !decoded_req_is_wr"
            else:
                return f"{strb_prefix} && !decoded_req_is_wr"
        elif isinstance(trigger, SignalNode):
            s = self.exp.dereferencer.get_value(trigger)
            if trigger.get_property('activehigh'):
                return str(s)
            else:
                return f"~{s}"
        else:
            # Trigger is a field or propref bit
            return str(self.exp.dereferencer.get_value(trigger))

    def get_rbuf_data(self, node: RegNode) -> str:
        return "rbuf_storage." + get_indexed_path(self.top_node, node) + ".data"

    def supports_lease(self, node: RegNode) -> bool:
        return (
            not node.external
            and not node.array_dimensions
            and bool(node.get_property('buffer_reads'))
            and node.get_property('rbuffer_trigger') == node
            and node.get_property('regwidth') > node.get_property('accesswidth')
        )

    def lease_prefix(self, node: RegNode) -> str:
        path = get_indexed_path(self.top_node, node)
        return "rlease_" + re.sub(r"\W+", "_", path) + "_"

    def get_lease_data(self, node: RegNode) -> str:
        return self.lease_prefix(node) + "data"

    def get_lease_oldest(self, node: RegNode) -> str:
        return self.lease_prefix(node) + "oldest"

    def get_lease_read_expr(self, node: RegNode, subword_idx: int) -> str:
        accesswidth = node.get_property('accesswidth')
        high = (subword_idx + 1) * accesswidth - 1
        low = subword_idx * accesswidth
        return f"{self.get_lease_data(node)}[{self.get_lease_oldest(node)}][{high}:{low}]"

    def get_lease_base_addr(self, node: RegNode) -> str:
        return str(SVInt(
            node.raw_absolute_address - self.top_node.raw_absolute_address,
            self.exp.ds.addr_width,
        ))

    def collect_lease_nodes(self) -> List[RegNode]:
        nodes: List[RegNode] = []
        rbuf = self

        class LeaseCollector(RDLListener):
            def enter_Reg(self, node: RegNode) -> None:
                if rbuf.supports_lease(node):
                    nodes.append(node)

        RDLWalker().walk(self.top_node, LeaseCollector(), skip_top=True)
        return nodes

    def get_lease_stall_expr(self) -> str:
        nodes = self.collect_lease_nodes()
        if not nodes:
            return "'0"
        return " | ".join(f"{self.lease_prefix(node)}low_full" for node in nodes)

    def get_stall_declarations(self) -> str:
        return "\n".join(
            f"logic {self.lease_prefix(node)}low_full;"
            for node in self.collect_lease_nodes()
        )

    def get_rd_stall_rhs(self, base_expr: str) -> str:
        lease_stall = self.get_lease_stall_expr()
        if lease_stall == "'0":
            return base_expr
        return f"({base_expr}) | {lease_stall}"
