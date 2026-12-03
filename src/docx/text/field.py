"""Field-related proxy objects for python-docx."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from dataclasses import field as dc_field
from typing import TYPE_CHECKING, Iterator, List, cast

from docx.oxml.ns import qn
from docx.oxml.parser import OxmlElement
from docx.oxml.text.field import CT_FldChar, CT_FldSimple, CT_InstrText
from docx.oxml.text.run import CT_R
from docx.shared import StoryChild

if TYPE_CHECKING:
    import docx.types as t
    from docx.oxml.text.paragraph import CT_P
    from docx.text.paragraph import Paragraph


@dataclass
class _FieldRecord:
    """Parsed location of a single field within a paragraph."""

    kind: str
    index: int
    order: int
    simple: CT_FldSimple | None = None
    begin: CT_FldChar | None = None
    begin_run: CT_R | None = None
    begin_index: int | None = None
    sep: CT_FldChar | None = None
    sep_run: CT_R | None = None
    sep_index: int | None = None
    end: CT_FldChar | None = None
    end_run: CT_R | None = None
    end_index: int | None = None
    instruction: List[CT_InstrText] = dc_field(default_factory=list)
    nested: List[_FieldRecord] = dc_field(default_factory=list)


def _iter_field_records(p: CT_P) -> List[_FieldRecord]:
    """Return records for all simple and complex fields in `p`, in begin order."""
    records: List[_FieldRecord] = []
    stack: List[_FieldRecord] = []
    order = 0

    for child_index, child in enumerate(list(p)):
        if child.tag == qn("w:fldSimple"):
            records.append(
                _FieldRecord(
                    kind="simple",
                    index=child_index,
                    order=order,
                    simple=cast(CT_FldSimple, child),
                )
            )
            order += 1
            continue

        if child.tag != qn("w:r"):
            continue

        for element in child:
            if element.tag == qn("w:fldChar"):
                fldChar = cast(CT_FldChar, element)
                fld_char_type = fldChar.get(qn("w:fldCharType"))

                if fld_char_type == "begin":
                    record = _FieldRecord(
                        kind="complex",
                        index=child_index,
                        order=order,
                        begin=fldChar,
                        begin_run=cast(CT_R, child),
                        begin_index=child_index,
                    )
                    if stack:
                        record_parent = stack[-1]
                        if record_parent.sep is not None:
                            record_parent.nested.append(record)
                    stack.append(record)
                    records.append(record)
                    order += 1

                elif fld_char_type == "separate":
                    if stack:
                        record = stack[-1]
                        record.sep = fldChar
                        record.sep_run = cast(CT_R, child)
                        record.sep_index = child_index

                elif fld_char_type == "end":
                    if stack:
                        record = stack.pop()
                        record.end = fldChar
                        record.end_run = cast(CT_R, child)
                        record.end_index = child_index

            elif element.tag == qn("w:instrText") and stack:
                stack[-1].instruction.append(cast(CT_InstrText, element))

    return sorted(records, key=lambda record: (record.index, record.order))


class Field(StoryChild):
    """Proxy object wrapping a simple or complex Word field."""

    def __init__(self, record: _FieldRecord, paragraph: Paragraph, parent: t.ProvidesStoryPart):
        super().__init__(parent)
        self._paragraph = paragraph
        self._p = paragraph._p
        self._record = record
        self._simple = record.simple
        self._begin = record.begin
        self._sep = record.sep
        self._end = record.end
        self._fldSimple = record.simple
        self._fldChar = record.begin
        self._element = self.element

    @property
    def element(self):
        """The `w:fldSimple` or `w:fldChar` begin element identifying this field."""
        return self._simple if self._simple is not None else self._begin

    @property
    def is_simple(self) -> bool:
        """True when this field is represented by a `w:fldSimple` element."""
        return self._simple is not None

    @property
    def is_complex(self) -> bool:
        """True when this field uses `begin`/`separate`/`end` field characters."""
        return self._simple is None

    @property
    def is_terminated(self) -> bool:
        """True when this field has a complete set of closing delimiters."""
        if self._simple is not None:
            return True
        return self._end is not None

    @property
    def code(self) -> str:
        """The field instruction (the text inside the field definition).

        For a complex field this is the concatenation of all `w:instrText` fragments,
        including the fragments Word splits across multiple runs.
        """
        if self._simple is not None:
            return self._simple.instr
        return "".join(str(element) for element in self._record.instruction)

    @code.setter
    def code(self, value: str):
        if self._simple is not None:
            self._simple.instr = value
            return

        instruction = self._record.instruction
        if not instruction:
            return

        instruction[0].text = value
        for fragment in instruction[1:]:
            fragment.text = ""

    @property
    def instruction(self) -> str:
        """Alias for :attr:`code`."""
        return self.code

    @instruction.setter
    def instruction(self, value: str):
        self.code = value

    @property
    def field_code(self) -> str:
        """Alias for :attr:`code`."""
        return self.code

    @field_code.setter
    def field_code(self, value: str):
        self.code = value

    @property
    def instruction_text(self) -> str:
        """Alias for :attr:`code`."""
        return self.code

    @instruction_text.setter
    def instruction_text(self, value: str):
        self.code = value

    @property
    def code_text(self) -> str:
        """Alias for :attr:`code`."""
        return self.code

    @code_text.setter
    def code_text(self, value: str):
        self.code = value

    @property
    def name(self) -> str:
        """The first token of the field instruction (e.g. ``LABEL``)."""
        return self.code.strip().split(maxsplit=1)[0] if self.code.strip() else ""

    @property
    def field_type(self) -> str:
        """``"simple"`` or ``"complex"`` according to the XML representation."""
        return "simple" if self.is_simple else "complex"

    @property
    def type(self) -> str:
        """Alias for :attr:`field_type`."""
        return self.field_type

    @property
    def index(self) -> int:
        """Zero-based position of this field among the paragraph's fields."""
        for index, field in enumerate(self._paragraph.fields):
            if field.element is self.element:
                return index
        raise ValueError("field is no longer present in its paragraph")

    @property
    def nested_fields(self) -> Fields:
        """Fields embedded in this field's result, in document order."""
        return Fields(
            Field(record, self._paragraph, self._paragraph)
            for record in self._record.nested
        )

    @property
    def result(self) -> str:
        """The displayed result, i.e. the cached value last written by Word."""
        if self._simple is not None:
            return self._simple.text
        return self._complex_result_text()

    @result.setter
    def result(self, value: str | None):
        if value is None:
            self.request_update()
            return
        text = str(value)
        if self._simple is not None:
            self._set_simple_result(text)
            return
        self._set_complex_result(text)

    @property
    def value(self) -> str:
        """Alias for :attr:`result`."""
        return self.result

    @value.setter
    def value(self, value: str):
        self.result = value

    @property
    def text(self) -> str:
        """Alias for :attr:`result`."""
        return self.result

    @text.setter
    def text(self, value: str):
        self.result = value

    @property
    def result_text(self) -> str:
        """Alias for :attr:`result`."""
        return self.result

    @result_text.setter
    def result_text(self, value: str):
        self.result = value

    @property
    def display_text(self) -> str:
        """Alias for :attr:`result`."""
        return self.result

    @property
    def result_value(self) -> str:
        """Alias for :attr:`result`."""
        return self.result

    @result_value.setter
    def result_value(self, value: str):
        self.result = value

    @property
    def cached_result(self) -> str:
        """Alias for :attr:`result`."""
        return self.result

    @cached_result.setter
    def cached_result(self, value: str):
        self.result = value

    @property
    def field_result(self) -> str:
        """Alias for :attr:`result`."""
        return self.result

    @field_result.setter
    def field_result(self, value: str):
        self.result = value

    @property
    def display(self) -> str:
        """Alias for :attr:`result`."""
        return self.result

    @display.setter
    def display(self, value: str):
        self.result = value

    @property
    def displayed_text(self) -> str:
        """Alias for :attr:`result`."""
        return self.result

    @property
    def dirty(self) -> bool:
        """True when the field is marked for recalculation by another application.

        Setting this value only records the request; it does not recalculate or change
        the cached result.
        """
        holder = self._simple if self._simple is not None else self._begin
        if holder is None:
            return False
        return holder.get(qn("w:dirty")) in ("1", "true", "on")

    @dirty.setter
    def dirty(self, value: bool):
        holder = self._simple if self._simple is not None else self._begin
        if holder is None:
            return
        if value:
            holder.set(qn("w:dirty"), "true")
        else:
            holder.attrib.pop(qn("w:dirty"), None)

    @property
    def is_dirty(self) -> bool:
        """Alias for :attr:`dirty`."""
        return self.dirty

    @is_dirty.setter
    def is_dirty(self, value: bool):
        self.dirty = value

    @property
    def update_requested(self) -> bool:
        """Alias for :attr:`dirty`."""
        return self.dirty

    @update_requested.setter
    def update_requested(self, value: bool):
        self.dirty = value

    @property
    def needs_update(self) -> bool:
        """Alias for :attr:`dirty`."""
        return self.dirty

    @needs_update.setter
    def needs_update(self, value: bool):
        self.dirty = value

    @property
    def is_update_requested(self) -> bool:
        """Alias for :attr:`dirty`."""
        return self.dirty

    @is_update_requested.setter
    def is_update_requested(self, value: bool):
        self.dirty = value

    @property
    def is_update_required(self) -> bool:
        """Alias for :attr:`dirty`."""
        return self.dirty

    def request_update(self) -> None:
        """Mark this field for recalculation without touching its cached result."""
        self.dirty = True

    def mark_dirty(self) -> None:
        """Alias for :meth:`request_update`."""
        self.request_update()

    def mark_for_update(self) -> None:
        """Alias for :meth:`request_update`."""
        self.request_update()

    def update(self) -> None:
        """Mark this field for recalculation without evaluating it here."""
        self.request_update()

    def set_result(self, value: str) -> None:
        """Replace the cached display result while preserving field delimiters."""
        self.result = value

    def update_result(self, value: str) -> None:
        """Alias for :meth:`set_result`."""
        self.result = value

    def set_value(self, value: str) -> None:
        """Alias for :meth:`set_result`."""
        self.result = value

    def update_value(self, value: str) -> None:
        """Alias for :meth:`set_result`."""
        self.result = value

    def _complex_result_text(self) -> str:
        sep_run = self._record.sep_run
        end_run = self._record.end_run
        if sep_run is None:
            return ""

        start = self._p.index(sep_run) + 1
        end = self._p.index(end_run) if end_run is not None else len(self._p)
        if start >= end:
            return ""

        parts: List[str] = []
        for element in list(self._p)[start:end]:
            if element.tag == qn("w:r"):
                parts.append(cast(CT_R, element).text)
            elif element.tag == qn("w:fldSimple"):
                parts.append(cast(CT_FldSimple, element).text)
            elif element.tag == qn("w:hyperlink"):
                parts.append(getattr(element, "text", "") or "")
        return "".join(parts)

    def _set_simple_result(self, text: str) -> None:
        fldSimple = self._simple
        if fldSimple is None:
            return

        rPr = _first_run_rPr(fldSimple)
        for child in list(fldSimple):
            if child.tag == qn("w:fldSimple"):
                continue
            fldSimple.remove(child)

        if not text:
            return
        r = cast(CT_R, OxmlElement("w:r"))
        if rPr is not None:
            r.append(copy.deepcopy(rPr))
        r.text = text
        fldSimple.insert(0, r)

    def _set_complex_result(self, text: str) -> None:
        record = self._record
        if record.end is None or record.end_run is None or record.end_index is None:
            return

        sep_run = record.sep_run
        if record.sep is None or sep_run is None:
            sep_run = self._insert_separator_run(record.end_run)
            if sep_run is None:
                return
            record.sep = cast(CT_FldChar, sep_run.find(qn("w:fldChar")))
            record.sep_run = sep_run
            self._sep = record.sep

        if sep_run is record.end_run:
            return

        sep_index = self._p.index(sep_run)
        end_index = self._p.index(record.end_run)
        removable = self._removable_result_runs(sep_index, end_index)
        rPr = _first_run_rPr_from(removable)
        for r in removable:
            self._p.remove(r)

        if not text:
            return

        r = cast(CT_R, OxmlElement("w:r"))
        if rPr is not None:
            r.append(copy.deepcopy(rPr))
        r.text = text
        sep_run.addnext(r)

    def _insert_separator_run(self, end_run: CT_R) -> CT_R | None:
        sep_run = cast(CT_R, OxmlElement("w:r"))
        fldChar = cast(CT_FldChar, OxmlElement("w:fldChar"))
        fldChar.set(qn("w:fldCharType"), "separate")
        sep_run.append(fldChar)
        end_run.addprevious(sep_run)
        return sep_run

    def _removable_result_runs(self, sep_index: int, end_index: int) -> List[CT_R]:
        """Runs in the result region that don't belong to a nested field."""
        nested_ranges = [
            (self._p.index(nested.begin_run), self._p.index(nested.end_run))
            for nested in self._record.nested
            if nested.begin_run is not None and nested.end_run is not None
        ]

        removable: List[CT_R] = []
        for index, element in enumerate(list(self._p)):
            if index <= sep_index or index >= end_index:
                continue
            if element.tag != qn("w:r"):
                continue
            if any(start <= index <= end for start, end in nested_ranges):
                continue
            removable.append(cast(CT_R, element))
        return removable


class Fields(list[Field]):
    """Sequence of |Field| proxies for the fields in a paragraph."""

    def __getitem__(self, key):
        if isinstance(key, str):
            return self.get(key)
        return super().__getitem__(key)

    def get(self, field_code: str) -> Field:
        """Return the first field whose instruction matches `field_code`."""
        for field in self:
            if field.code.strip() == field_code.strip():
                return field
        raise KeyError(field_code)

    def __iter__(self) -> Iterator[Field]:  # pyright: ignore[reportIncompatibleMethodOverride]
        return super().__iter__()


def fields_in_paragraph(paragraph: Paragraph) -> Fields:
    """Return |Fields| for `paragraph`."""
    return Fields(
        Field(record, paragraph, paragraph) for record in _iter_field_records(paragraph._p)
    )


def _first_run_rPr(parent) -> object | None:
    r = parent.find(qn("w:r"))
    if r is None:
        return None
    return r.find(qn("w:rPr"))


def _first_run_rPr_from(runs: List[CT_R]) -> object | None:
    for r in runs:
        rPr = r.find(qn("w:rPr"))
        if rPr is not None:
            return rPr
    return None


# -- descriptive aliases for downstream code that distinguishes field forms --
SimpleField = Field
ComplexField = Field
FieldCollection = Fields
