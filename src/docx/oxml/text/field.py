"""Custom element classes related to Word fields."""

from __future__ import annotations

from typing import TYPE_CHECKING, List, cast

from docx.oxml.parser import OxmlElement
from docx.oxml.simpletypes import ST_OnOff, ST_String
from docx.oxml.text.run import CT_Text
from docx.oxml.xmlchemy import (
    BaseOxmlElement,
    OptionalAttribute,
    RequiredAttribute,
    ZeroOrMore,
)

if TYPE_CHECKING:
    from docx.oxml.text.run import CT_R


class CT_FldChar(BaseOxmlElement):
    """`<w:fldChar>` element, one of the three complex-field delimiters."""

    fldCharType: str = RequiredAttribute(  # pyright: ignore[reportAssignmentType]
        "w:fldCharType", ST_String
    )
    dirty: bool = OptionalAttribute(  # pyright: ignore[reportAssignmentType]
        "w:dirty", ST_OnOff, default=False
    )

    @property
    def type(self) -> str:
        """The value of the `w:fldCharType` attribute."""
        return self.fldCharType


class CT_InstrText(CT_Text):
    """`<w:instrText>` element, a fragment of a complex-field instruction."""


class CT_FldSimple(BaseOxmlElement):
    """`<w:fldSimple>` element, a field with its result as direct children."""

    instr: str = OptionalAttribute(  # pyright: ignore[reportAssignmentType]
        "w:instr", ST_String, default=""
    )
    dirty: bool = OptionalAttribute(  # pyright: ignore[reportAssignmentType]
        "w:dirty", ST_OnOff, default=False
    )
    r_lst: List[CT_R]

    r = ZeroOrMore("w:r")

    @classmethod
    def new(cls, instr: str) -> CT_FldSimple:
        """Return a new `w:fldSimple` element having instruction `instr`."""
        fldSimple = cast(CT_FldSimple, OxmlElement("w:fldSimple"))
        fldSimple.instr = instr
        return fldSimple

    @property
    def text(self) -> str:  # pyright: ignore[reportIncompatibleMethodOverride]
        """The displayed result text of this simple field.

        Runs, hyperlinks, and nested simple fields are translated to their text
        equivalent. Instruction text stored in the `w:instr` attribute is deliberately
        excluded because it is not displayed.
        """
        return "".join(e.text for e in self.xpath("w:r | w:hyperlink | w:fldSimple"))
