from typing import TYPE_CHECKING, List

from systemrdl.rdltypes import OnReadType

from .bases import NextStateConditional

if TYPE_CHECKING:
    from systemrdl.node import FieldNode

class _OnRead(NextStateConditional):
    onreadtype = None # type: OnReadType
    def is_match(self, field: 'FieldNode') -> bool:
        return field.get_property('onread') == self.onreadtype

    def _get_base_predicate(self, field: 'FieldNode') -> str:
        if field.parent.get_property('buffer_reads'):
            # Is buffered read. Use alternate strobe
            rstrb = self.exp.read_buffering.get_trigger(field.parent)
            return str(rstrb)
        else:
            # is regular register
            strb = self.exp.dereferencer.get_access_strobe(field)
            return f"{strb} && !decoded_req_is_wr"

    def get_predicate(self, field: 'FieldNode') -> str:
        predicate = self._get_base_predicate(field)
        if self.is_clear_action:
            hw_event = self.exp.field_logic.get_hw_event_strobe(field)
            if hw_event:
                # When hardware supplies a new event in the same cycle, let
                # the hardware conditional combine it with the clear.
                predicate = f"({predicate}) && !({hw_event})"
        return predicate


class ClearOnRead(_OnRead):
    comment = "SW clear on read"
    onreadtype = OnReadType.rclr
    is_clear_action = True

    def get_assignments(self, field: 'FieldNode') -> List[str]:
        return [
            "next_c = '0;",
            "load_next_c = '1;",
        ]

    def get_clear_mask(self, field: 'FieldNode') -> str:
        return "'1"

    def get_clear_predicate(self, field: 'FieldNode') -> str:
        return self._get_base_predicate(field)


class SetOnRead(_OnRead):
    comment = "SW set on read"
    onreadtype = OnReadType.rset

    def get_assignments(self, field: 'FieldNode') -> List[str]:
        return [
            "next_c = '1;",
            "load_next_c = '1;",
        ]
