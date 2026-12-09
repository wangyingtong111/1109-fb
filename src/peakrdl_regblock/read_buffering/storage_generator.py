from systemrdl.node import FieldNode, RegNode, AddressableNode
from systemrdl.walker import WalkerAction

from ..struct_generator import RDLStructGenerator

class RBufStorageStructGenerator(RDLStructGenerator):
    def __init__(self, rbuf=None) -> None:
        super().__init__()
        self.rbuf = rbuf

    def enter_AddressableComponent(self, node: AddressableNode) -> WalkerAction:
        if node.external :
            return WalkerAction.SkipDescendants
        return WalkerAction.Continue

    def enter_Field(self, node: FieldNode) -> None:
        # suppress parent class's field behavior
        pass

    def enter_Reg(self, node: RegNode) -> None:
        super().enter_Reg(node)

        if not node.get_property('buffer_reads') or node.external:
            return

        if self.rbuf is not None and self.rbuf.supports_lease(node):
            return

        regwidth = node.get_property('regwidth')
        self.add_member("data", regwidth)
