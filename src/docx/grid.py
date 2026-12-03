# pyright: reportPrivateUsage=false

"""Stable, re-readable structural model of Word tables.

The proxy classes in :mod:`docx.table` present a table as a rectangular grid of
|_Cell| objects. Where a cell spans more than one layout-grid position -- because of
a horizontal ``gridSpan`` or a vertical ``vMerge`` -- the *same* cell is repeated in
more than one grid position, and rows can even leave layout-grid positions entirely
unpopulated (``gridBefore``/``gridAfter``). That makes grid position alone unsuitable
as a long-lived, re-readable reference to a piece of business content.

The objects in this module separate three things that the grid view conflates:

* A :class:`CellDeclaration` -- a single real ``<w:tc>`` element that *declares* a
  piece of content. A merged cell is reported exactly once even though it covers
  multiple grid positions.
* A :class:`GridPosition` -- one layout-grid cell. A grid position is either occupied
  (mapping back to its :class:`CellDeclaration`) or *missing* because the row omits
  that grid position rather than merging across it.
* A :class:`BlockPath` -- a structural address built from ordinal positions in the XML
  tree, not object identity. A path survives saving and re-opening a document and can
  be resolved back to the same material.
"""

from __future__ import annotations

import enum
from typing import TYPE_CHECKING, Iterator, NamedTuple, Tuple, Union, cast

from docx.oxml.ns import qn
from docx.shared import Parented

if TYPE_CHECKING:
    from typing import Protocol

    from docx.oxml.document import CT_Body
    from docx.oxml.table import CT_Row, CT_Tbl, CT_Tc
    from docx.table import Table, _Cell
    from docx.text.paragraph import Paragraph

    class BlockPathResolver(Protocol):
        """Structural type for objects able to resolve a :class:`BlockPath`."""

        def resolve_block_path(
            self, path: BlockPath
        ) -> Table | _Cell | Paragraph: ...

# -- A single step of a :class:`BlockPath`. --
#
# Each step is a ``(kind, ordinal)`` tuple where `kind` is one of the ``STEP_*`` string
# constants below and `ordinal` is the zero-based index among siblings of that kind.
PathStep = Tuple[str, int]


#: Step kind selecting a top-level table by its ordinal among body block items.
STEP_TABLE = "table"
#: Step kind selecting a row by its ordinal among the rows of a table.
STEP_ROW = "row"
#: Step kind selecting a cell declaration by its ordinal among the ``<w:tc>`` elements
#: of a row (grid placeholders introduced by spans are not counted).
STEP_CELL = "cell"
#: Step kind selecting a nested table by its ordinal among the tables of a cell.
STEP_NESTED_TABLE = "nested-table"
#: Step kind selecting a paragraph by its ordinal among block-level siblings.
STEP_PARAGRAPH = "paragraph"


class GridState(enum.Enum):
    """State of a single layout-grid position.

    * :attr:`OCCUPIED` -- the position is covered by a real ``<w:tc>`` element.
    * :attr:`MISSING` -- the position is omitted by the row (``gridBefore`` /
      ``gridAfter``); there is no cell here and the position must not be silently
      attached to a neighbouring cell.
    """

    OCCUPIED = "occupied"
    MISSING = "missing"


class BlockPath(NamedTuple):
    """A structural address of a block item that survives save and re-open.

    A path is a sequence of :data:`PathStep` values, each addressing the next element by
    its ordinal position among its same-kind siblings. Because ordinals are derived from
    the XML structure rather than in-memory object addresses, the same path resolves to
    the same material after a document is saved and re-opened.
    """

    steps: Tuple[PathStep, ...]

    def __str__(self) -> str:
        return "/".join(f"{kind}[{ordinal}]" for kind, ordinal in self.steps)

    @property
    def is_nested(self) -> bool:
        """|True| if this path addresses material inside a nested table."""
        return any(kind == STEP_NESTED_TABLE for kind, _ in self.steps)

    def append(self, kind: str, ordinal: int) -> BlockPath:
        """Return a new path extending this one with a single ``(kind, ordinal)`` step."""
        return BlockPath(self.steps + ((kind, ordinal),))

    @classmethod
    def for_element(cls, element: CT_Tbl | CT_Tc) -> BlockPath:
        """Return the :class:`BlockPath` locating `element` from the document body."""
        return cls(tuple(_iter_steps_for(element)))

    def resolve(self, document: object) -> Union[Table, _Cell, Paragraph]:
        """Resolve this path against `document`, returning the addressed proxy object.

        `document` is a |Document| (typed as `object` here to avoid an import cycle).
        Raises :class:`LookupError` if the path no longer matches the document.
        """
        resolver = cast("BlockPathResolver", document)
        return cast("Union[Table, _Cell, Paragraph]", resolver.resolve_block_path(self))


class CellDeclaration(Parented):
    """A single real ``<w:tc>`` element that declares cell content.

    A horizontally- or vertically-merged cell produces exactly one
    :class:`CellDeclaration`, even though it occupies more than one layout-grid
    position. Two cells that happen to contain identical text remain two distinct
    declarations because each has its own element and its own :class:`BlockPath`.
    """

    def __init__(self, tc: CT_Tc, table: Table, declaration_id: int):
        super(CellDeclaration, self).__init__(table)
        self._tc = tc
        self._table = table
        self._declaration_id = declaration_id

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, CellDeclaration):
            return NotImplemented
        return self.path == other.path

    def __hash__(self) -> int:
        return hash(self.path)

    def __repr__(self) -> str:
        return (
            f"CellDeclaration(id={self.declaration_id!r}, path={self.path!s}, "
            f"text={self.text!r})"
        )

    @property
    def cell(self) -> _Cell:
        """A fresh |_Cell| proxy over this declaration's ``<w:tc>`` element."""
        from docx.table import _Cell  # local: avoid import cycle

        return _Cell(self._tc, self._table)

    @property
    def column_span(self) -> Tuple[int, int]:
        """The real layout-grid column range ``(first, last_past)`` covered by this cell.

        The tuple is a half-open interval, so ``range(*column_span)`` yields every
        layout-grid column the physical cell occupies across its horizontal span.
        """
        left = self._tc.grid_offset
        return (left, left + self._tc.grid_span)

    @property
    def row_span(self) -> Tuple[int, int]:
        """The real layout-grid row range ``(first, last_past)`` of this cell.

        This spans every row covered by a vertical merge (``vMerge``); a normal cell
        returns a single-row interval.
        """
        return (self._tc.top, self._tc.bottom)

    @property
    def declaration_id(self) -> int:
        """Stable ordinal of this declaration among the table's real cells.

        Declarations are numbered in row-major, left-to-right order over the
        ``<w:tc>`` elements, so the value is independent of any grid placeholders
        introduced by spans.
        """
        return self._declaration_id

    @property
    def is_empty(self) -> bool:
        """|True| if this is a real declaration that currently contains no text.

        An empty *real* cell still has a declaration and a :attr:`path`; this differs
        from a :attr:`GridState.MISSING` grid position, which has no declaration at all.
        """
        return self.text == ""

    @property
    def path(self) -> BlockPath:
        """The :class:`BlockPath` that locates this cell after save and re-open."""
        return BlockPath.for_element(self._tc)

    @property
    def text(self) -> str:
        """The text content of the cell (empty string when the cell has no text)."""
        return self.cell.text


class GridPosition(Parented):
    """One layout-grid position and the material that occupies it.

    A uniformly-sized table has one grid position per row/column intersection. A grid
    position either:

    * is *occupied* by a :class:`CellDeclaration` (and reports the real column range and
      physical cell behind it), or
    * is *missing* because its row omits that grid position, in which case
      :attr:`declaration` is |None| and :attr:`state` is :attr:`GridState.MISSING`.
    """

    def __init__(
        self,
        table: Table,
        row_idx: int,
        col_idx: int,
        state: GridState,
        declaration: CellDeclaration | None,
        is_placeholder: bool = False,
    ):
        super(GridPosition, self).__init__(table)
        self._table = table
        self._row_idx = row_idx
        self._col_idx = col_idx
        self._state = state
        self._declaration = declaration
        self._is_placeholder = is_placeholder

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, GridPosition):
            return NotImplemented
        return self.path == other.path and self.state == other.state

    def __hash__(self) -> int:
        return hash((self.path, self.state))

    def __repr__(self) -> str:
        return (
            f"GridPosition(row={self.row_index}, col={self.column_index}, "
            f"state={self.state.value})"
        )

    @property
    def cell(self) -> _Cell | None:
        """The |_Cell| occupying this grid position, or |None| when it is missing."""
        return None if self._declaration is None else self._declaration.cell

    @property
    def column_index(self) -> int:
        """Zero-based layout-grid column index of this position."""
        return self._col_idx

    @property
    def column_span(self) -> Tuple[int, int] | None:
        """Real column range ``(first, last_past)`` of the occupying cell, or |None|.

        A merged cell reports the full interval it covers, so an export can tell which
        physical cell backs any grid position. Returns |None| for a missing position.
        """
        return None if self._declaration is None else self._declaration.column_span

    @property
    def declaration(self) -> CellDeclaration | None:
        """The real :class:`CellDeclaration` here, or |None| for a missing position."""
        return self._declaration

    @property
    def is_missing(self) -> bool:
        """|True| if the row omits this grid position rather than merging across it."""
        return self._state is GridState.MISSING

    @property
    def is_placeholder(self) -> bool:
        """|True| if this occupied position repeats another position's real cell.

        A merged cell covers several grid positions; only one of them is the physical
        cell's own position while the others are placeholders that report the same
        :class:`CellDeclaration`. Missing positions are not placeholders.
        """
        return self._is_placeholder

    @property
    def path(self) -> BlockPath:
        """Path of the occupying declaration, or of the grid position if missing."""
        if self._declaration is not None:
            return self._declaration.path
        return self._table.path.append(STEP_ROW, self._row_idx)

    @property
    def physical_cell(self) -> _Cell | None:
        """The physical |_Cell| that occupies this position, or |None| if missing.

        Placeholder grid positions inside a span return the single underlying physical
        cell, so all covered positions trace back to the same real declaration.
        """
        return self.cell

    @property
    def row_index(self) -> int:
        """Zero-based layout-grid row index of this position."""
        return self._row_idx

    @property
    def state(self) -> GridState:
        """The :class:`GridState` (occupied or missing) of this grid position."""
        return self._state


def iter_block_path_steps(element: object) -> Iterator[PathStep]:
    """Generate the :class:`BlockPath` steps locating `element` from the document body.

    Walks the ancestor chain from `element` up to the ``<w:body>``, recording the ordinal
    of each table, row, cell and nested table encountered.
    """
    yield from _iter_steps_for(cast("CT_Tbl | CT_Tc", element))


def _iter_steps_for(element: CT_Tbl | CT_Tc) -> Iterator[PathStep]:
    """Internal: yield path steps for `element`, outermost first."""
    steps: list[PathStep] = []
    current: CT_Tbl | CT_Tc | CT_Row | CT_Body | None = element
    while current is not None and current.tag != qn("w:body"):
        tag = current.tag
        if tag == qn("w:tc"):
            tc = cast("CT_Tc", current)
            steps.append((STEP_CELL, tc._tr.tc_lst.index(tc)))
        elif tag == qn("w:tr"):
            row = cast("CT_Row", current)
            steps.append((STEP_ROW, row.tr_idx))
        elif tag == qn("w:tbl"):
            tbl = cast("CT_Tbl", current)
            parent = tbl.getparent()
            if parent is not None and parent.tag == qn("w:tc"):
                parent_tc = cast("CT_Tc", parent)
                steps.append((STEP_NESTED_TABLE, parent_tc.tbl_lst.index(tbl)))
            else:
                # -- a table not nested in a cell is a top-level body table; its ordinal
                # -- is among the body's table elements.
                body = tbl.xpath("./ancestor::w:body[position()=1]")
                ordinal = body[0].tbl_lst.index(tbl) if body else 0
                steps.append((STEP_TABLE, ordinal))
        current = cast("CT_Tbl | CT_Tc | CT_Row | CT_Body | None", current.getparent())
    yield from reversed(steps)
