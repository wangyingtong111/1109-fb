from typing import TYPE_CHECKING, Optional

from systemrdl.node import RegNode, AddressableNode
from systemrdl.walker import WalkerAction

from ..forloop_generator import RDLForLoopGenerator

if TYPE_CHECKING:
    from . import ReadBuffering

class RBufLogicGenerator(RDLForLoopGenerator):
    i_type = "genvar"
    def __init__(self, rbuf: 'ReadBuffering') -> None:
        super().__init__()
        self.rbuf = rbuf
        self.exp = rbuf.exp
        self.template = self.exp.jj_env.get_template(
            "read_buffering/template.sv"
        )
        self.lease_template = self.exp.jj_env.get_template(
            "read_buffering/lease_template.sv"
        )

    def enter_AddressableComponent(self, node: AddressableNode) -> Optional[WalkerAction]:
        if node.external:
            return WalkerAction.SkipDescendants
        return super().enter_AddressableComponent(node)

    def enter_Reg(self, node: RegNode) -> None:
        super().enter_Reg(node)

        if not node.get_property('buffer_reads') or node.external:
            return

        context = {
            'node': node,
            'rbuf': self.rbuf,
            'get_assignments': self.get_assignments,
            'get_always_ff_event': self.exp.dereferencer.get_always_ff_event,
            'get_resetsignal': self.exp.dereferencer.get_resetsignal,
        }
        if self.rbuf.supports_lease(node):
            prefix = self.rbuf.lease_prefix(node)
            regwidth = node.get_property('regwidth')
            accesswidth = node.get_property('accesswidth')
            subword_count = regwidth // accesswidth
            upper_mask_literal = (
                f"{subword_count}'b{'1' * (subword_count - 1)}0"
            )
            low_mask_literal = (
                f"{subword_count}'b{'0' * (subword_count - 1)}1"
            )
            context.update({
                'prefix': prefix,
                'regwidth': regwidth,
                'subword_count': subword_count,
                'upper_mask_literal': upper_mask_literal,
                'low_mask_literal': low_mask_literal,
                'strobe_vector': self.exp.dereferencer.get_access_strobe(
                    node, reduce_substrobes=False
                ),
                'low_trigger': self.rbuf.get_trigger(node),
                'base_addr': self.rbuf.get_lease_base_addr(node),
                'reset': self.exp.cpuif.reset,
                'capture_assignments_slot0': self.get_assignments(
                    node, f"{prefix}data[0]"
                ),
                'capture_assignments_slot1': self.get_assignments(
                    node, f"{prefix}data[1]"
                ),
            })
            self.add_content(self.lease_template.render(context))
            return
        self.add_content(self.template.render(context))



    def get_assignments(self, node: RegNode, data: Optional[str] = None) -> str:
        if data is None:
            data = self.rbuf.get_rbuf_data(node)
        bidx = 0
        s = []
        for field in node.fields():
            if bidx < field.low:
                # zero padding before field
                s.append(f"{data}[{field.low-1}:{bidx}] <= '0;")

            value = self.exp.dereferencer.get_value(field)
            if field.msb < field.lsb:
                # Field gets bitswapped since it is in [low:high] orientation
                value = f"{{<<{{{value}}}}}"
            s.append(f"{data}[{field.high}:{field.low}] <= {value};")

            bidx = field.high + 1

        regwidth = node.get_property('regwidth')
        if bidx < regwidth:
            # zero padding after last field
            s.append(f"{data}[{regwidth-1}:{bidx}] <= '0;")

        return "\n".join(s)
