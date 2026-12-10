from typing import TYPE_CHECKING, Optional, Union
import textwrap

from systemrdl.node import AddrmapNode, RegNode, FieldNode, SignalNode

from .storage_generator import WBufStorageStructGenerator
from .implementation_generator import WBufLogicGenerator, WBufCommitRejectGenerator
from ..utils import get_indexed_path
from ..sv_int import SVInt

if TYPE_CHECKING:
    from ..exporter import RegblockExporter


class WriteBuffering:
    def __init__(self, exp:'RegblockExporter'):
        self.exp = exp

    @property
    def top_node(self) -> 'AddrmapNode':
        return self.exp.ds.top_node


    def get_storage_struct(self) -> str:
        struct_gen = WBufStorageStructGenerator(self)
        s = struct_gen.get_struct(self.top_node, "wbuf_storage_t")
        assert s is not None
        return s + "\nwbuf_storage_t wbuf_storage;"


    def get_implementation(self) -> str:
        gen = WBufLogicGenerator(self)
        s = gen.get_content(self.top_node)
        assert s is not None
        return s

    def get_commit_reject_logic(self) -> str:
        gen = WBufCommitRejectGenerator(self)
        s = gen.get_content(self.top_node)
        if s is None:
            # No software-writable triggers on gated buffers.
            # Rejection can never be reported via the cpu interface
            return "assign decoded_commit_reject = '0;"
        return (
            "always_comb begin\n"
            "    decoded_commit_reject = '0;\n"
            + textwrap.indent(s, "    ") +
            "\nend"
        )

    def get_wbuf_prefix(self, node: Union[RegNode, FieldNode]) -> str:
        if isinstance(node, FieldNode):
            node = node.parent
        wbuf_prefix = "wbuf_storage." + get_indexed_path(self.top_node, node)
        return wbuf_prefix

    def get_write_strobe(self, node: Union[RegNode, FieldNode]) -> str:
        prefix = self.get_wbuf_prefix(node)
        strobe = f"{prefix}.pending && {self.get_trigger(node)}"
        gate = self.get_aligned_gate(node)
        if gate is not None:
            # Commit is qualified by the gate
            strobe += f" && {gate}"
        return strobe

    def get_gate(self, node: Union[RegNode, FieldNode]) -> Optional[Union[SVInt, str]]:
        """
        Returns the Verilog expression for the register's commit gate, aligned
        to the current cycle.
        If the register is not gated, returns None.
        """
        if isinstance(node, FieldNode):
            node = node.parent
        gate = node.get_property('wbuffer_gate')
        if gate is None:
            return None

        if isinstance(gate, SignalNode):
            s = self.exp.dereferencer.get_value(gate)
            if gate.get_property('activehigh'):
                return s
            else:
                return f"~{s}"
        else:
            # Gate is a field or propref bit
            return self.exp.dereferencer.get_value(gate)

    def get_aligned_gate(self, node: Union[RegNode, FieldNode]) -> Optional[Union[SVInt, str]]:
        """
        Returns the Verilog expression for the register's commit gate, aligned
        to the commit trigger's timing.
        If the register is not gated, returns None.
        """
        if isinstance(node, FieldNode):
            node = node.parent
        if node.get_property('wbuffer_gate') is None:
            return None

        trigger = node.get_property('wbuffer_trigger')
        if isinstance(trigger, RegNode) and trigger == node:
            # register is its own trigger
            # use the delayed gate signal, aligned with the delayed trigger
            return self.get_wbuf_prefix(node) + ".gate_q"
        else:
            return self.get_gate(node)

    def get_raw_trigger(self, node: 'RegNode') -> Union[SVInt, str]:
        trigger = node.get_property('wbuffer_trigger')

        if isinstance(trigger, RegNode):
            # Trigger is a register.
            # trigger when uppermost address of the register is written
            regwidth = trigger.get_property('regwidth')
            accesswidth = trigger.get_property('accesswidth')
            strb_prefix = self.exp.dereferencer.get_access_strobe(trigger, reduce_substrobes=False)

            if accesswidth < regwidth:
                n_subwords = regwidth // accesswidth
                return f"{strb_prefix}[{n_subwords-1}] && decoded_req_is_wr"
            else:
                return f"{strb_prefix} && decoded_req_is_wr"
        elif isinstance(trigger, SignalNode):
            s = self.exp.dereferencer.get_value(trigger)
            if trigger.get_property('activehigh'):
                return s
            else:
                return f"~{s}"
        else:
            # Trigger is a field or propref bit
            return self.exp.dereferencer.get_value(trigger)

    def get_trigger(self, node: Union[RegNode, FieldNode]) -> Union[SVInt, str]:
        if isinstance(node, FieldNode):
            node = node.parent
        trigger = node.get_property('wbuffer_trigger')

        if isinstance(trigger, RegNode) and trigger == node:
            # register is its own trigger
            # use the delayed trigger signal
            return self.get_wbuf_prefix(node) + ".trigger_q"
        else:
            return self.get_raw_trigger(node)
