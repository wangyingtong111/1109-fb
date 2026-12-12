from typing import TYPE_CHECKING, Any

from systemrdl.udp import UDPDefinition
from systemrdl.component import Field

if TYPE_CHECKING:  # pragma: no cover
    from systemrdl.node import Node


class EnumCheck(UDPDefinition):
    """
    Enables software write-enumeration checking (a.k.a. "mode constraint") on
    a field that is encoded with a user-defined enumeration.

    When enabled, a software write is only allowed to change the field if the
    value driven into the field matches one of the enum's legal members.
    Writes that would otherwise load a reserved encoding are rejected for the
    constrained field while the rest of the write transaction is unaffected.
    """

    name = "enum_check"
    valid_components = {Field}
    valid_type = bool

    def get_unassigned_default(self, node: "Node") -> Any:
        return False
