from typing import TYPE_CHECKING, List

from systemrdl.node import FieldNode, AddressableNode
from systemrdl.walker import WalkerAction

from .forloop_generator import RDLForLoopGenerator
from .sv_int import SVInt

if TYPE_CHECKING:
    from .exporter import RegblockExporter


class EnumCheckGenerator(RDLForLoopGenerator):
    """
    Generates the per-field software mode-constraint logic for fields that
    enable the 'enum_check' property.

    For every constrained field it emits, inside the field's combinational
    process, a flag that is asserted whenever the in-flight write would load
    a value that is not one of the field's legal enumeration members. The
    field's own write bit-enable is locally qualified by this flag so the
    reserved encoding is never latched, while neighbouring fields sharing the
    transaction (or even the same byte) continue to update normally.
    """

    i_type = "genvar"

    def __init__(self, exp: 'RegblockExporter') -> None:
        super().__init__()
        self.exp = exp

    def get_implementation(self) -> str:
        content = self.get_content(self.exp.ds.top_node)
        if content is None:
            return ""
        return content

    def get_field_implementation(self, node: FieldNode) -> str:
        """
        Render only the mode-constraint statements belonging to a single field,
        for inline use inside that field's combinational process.
        """
        if not self.exp.field_logic.is_enum_checked(node):
            return ""
        gen = EnumCheckGenerator(self.exp)
        return "\n".join(gen._field_statements(node))

    def get_illegal_write_expr(self, node: FieldNode) -> str:
        """
        Return the self-contained boolean expression that is high when the
        in-flight write would load a reserved encoding into this field.

        The expression references only bus/decoded signals, so it can safely be
        reused both to flag the error and to gate the field's write enables
        without creating a combinational self-dependency.
        """
        field_logic = self.exp.field_logic
        accesswidth = node.parent.get_property("accesswidth")
        # A sw-writable field cannot span multiple subwords (10.6.1-f), so a
        # single subword index covers the whole field.
        sidx = node.low // accesswidth

        data = field_logic.get_wr_data(node, sidx)
        biten = field_logic.get_wr_biten(node, sidx)
        write_strobe = self._get_write_strobe(node)
        legal_values = [member.value for member in node.get_property('encode')]
        legal_expr = self._legal_compare(node, data, legal_values)
        return f"{write_strobe} && |({biten}) && !({legal_expr})"

    def _field_statements(self, node: FieldNode) -> List[str]:
        err_id = self.exp.field_logic.get_enum_check_identifier(node)
        return [
            f"// Mode constraint for {node.get_path()}",
            f"{err_id} = {self.get_illegal_write_expr(node)};",
        ]

    def enter_AddressableComponent(self, node: AddressableNode) -> WalkerAction:
        super().enter_AddressableComponent(node)
        if node.external:
            return WalkerAction.SkipDescendants
        return WalkerAction.Continue

    def enter_Field(self, node: FieldNode) -> None:
        if not self.exp.field_logic.is_enum_checked(node):
            return
        for statement in self._field_statements(node):
            self.add_content(statement)

    def _get_write_strobe(self, node: FieldNode) -> str:
        if node.parent.get_property('buffer_writes'):
            return self.exp.write_buffering.get_write_strobe(node)
        strb = self.exp.dereferencer.get_access_strobe(node)
        return f"{strb} && decoded_req_is_wr"

    def _legal_compare(
        self, node: FieldNode, data: str, legal_values: List[int]
    ) -> str:
        terms = [f"({data} == {SVInt(value, node.width)})" for value in legal_values]
        return " || ".join(terms)


class EnumCheckErrorReduceGenerator(RDLForLoopGenerator):
    """
    Reduces the per-field reserved-encoding flags into a single combinational
    ``err`` term, mirroring how parity errors are aggregated. Only fields that
    are actually the target of the in-flight write assert their flag, so the
    aggregate is naturally bounded by the active transaction.
    """

    def __init__(self, exp: 'RegblockExporter') -> None:
        super().__init__()
        self.exp = exp

    def get_implementation(self) -> str:
        content = self.get_content(self.exp.ds.top_node)
        if content is None:
            return ""
        return content

    def enter_AddressableComponent(self, node: AddressableNode) -> WalkerAction:
        super().enter_AddressableComponent(node)
        if node.external:
            return WalkerAction.SkipDescendants
        return WalkerAction.Continue

    def enter_Field(self, node: FieldNode) -> None:
        if self.exp.field_logic.is_enum_checked(node):
            self.add_content(
                f"err |= {self.exp.field_logic.get_enum_check_identifier(node)};"
            )
