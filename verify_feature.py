"""End-to-end verification for the stable table structural model (docx.grid)."""

from __future__ import annotations

import os

SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_scratch")
os.makedirs(SCRATCH, exist_ok=True)
_counter = {"n": 0}


def _tmp_doc() -> str:
    _counter["n"] += 1
    return os.path.join(SCRATCH, f"doc_{_counter['n']}.docx")

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.grid import (
    STEP_CELL,
    STEP_NESTED_TABLE,
    STEP_ROW,
    STEP_TABLE,
    BlockPath,
    GridState,
)
from docx.oxml.ns import qn
from docx.oxml.table import CT_Tbl, CT_Tc
from docx.oxml.parser import parse_xml
from docx.oxml.ns import nsdecls


def make_table_2x2_top_merged() -> Document:
    """Row 0: two left grid columns merged into one physical cell writing 'Ready'.

    Row 1: two independent physical cells, each also writing 'Ready'.
    """
    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    # horizontal merge of the two top cells
    top = table.cell(0, 0).merge(table.cell(0, 1))
    top.text = "Ready"
    table.cell(1, 0).text = "Ready"
    table.cell(1, 1).text = "Ready"
    return doc


def test_three_real_declarations():
    doc = make_table_2x2_top_merged()
    table = doc.tables[0]

    declarations = table.cell_declarations
    assert len(declarations) == 3, f"expected 3 real declarations, got {len(declarations)}"

    # all three say Ready, but they are distinct declarations with distinct paths
    texts = [d.text for d in declarations]
    assert texts == ["Ready", "Ready", "Ready"]
    paths = [d.path for d in declarations]
    assert len(set(paths)) == 3, "two identical-text cells must keep independent paths"
    print("PASS three real declarations, distinct paths:", [str(p) for p in paths])

    # top row: one declaration covers two grid positions, text reported once
    grid = list(table.iter_grid_positions())
    assert len(grid) == 4
    top_positions = [g for g in grid if g.row_index == 0]
    assert all(g.state is GridState.OCCUPIED for g in top_positions)
    assert top_positions[0].declaration is top_positions[1].declaration
    assert top_positions[0].declaration.text == "Ready"

    # second row: each grid position has its own declaration / location
    bottom = [g for g in grid if g.row_index == 1]
    assert bottom[0].declaration is not bottom[1].declaration
    assert bottom[0].path != bottom[1].path
    print("PASS merged top cell reported once; bottom cells independent")


def test_save_reopen_same_path():
    doc = make_table_2x2_top_merged()
    table = doc.tables[0]
    before = [d.path for d in table.cell_declarations]

    path = _tmp_doc()
    doc.save(path)
    reopened = Document(path)

    rtable = reopened.tables[0]
    after = [d.path for d in rtable.cell_declarations]
    assert before == after, f"paths changed after reopen:\n{before}\n{after}"

    # resolve each recorded path back to the same material
    for p in before:
        resolved = reopened.resolve_block_path(p)
        assert resolved.text == "Ready"
    print("PASS paths stable across save/reopen and resolve to same material")


def test_nested_table_from_real_parent_cell():
    doc = Document()
    table = doc.add_table(rows=1, cols=1)
    parent_cell = table.cell(0, 0)
    nested = parent_cell.add_table(rows=1, cols=1)
    nested.cell(0, 0).text = "Ready"

    parent_decl = parent_cell.declaration
    # the nested table is reached through the same parent reference
    nested_path = parent_cell.table_path(0)
    assert nested_path.steps[:-1] == parent_decl.path.steps
    assert nested_path.steps[-1] == (STEP_NESTED_TABLE, 0)

    # the nested table's own first cell path extends the parent path
    nested_tbl = parent_cell.tables[0]
    nested_decl = nested_tbl.cell_declarations[0]
    assert nested_decl.text == "Ready"
    assert nested_decl.path.steps[: len(parent_decl.path.steps)] == parent_decl.path.steps
    assert (STEP_NESTED_TABLE, 0) in nested_decl.path.steps

    path = _tmp_doc()
    doc.save(path)
    reopened = Document(path)

    resolved_nested_cell = reopened.resolve_block_path(nested_decl.path)
    assert resolved_nested_cell.text == "Ready"
    # walking back through the same parent reference
    resolved_parent = reopened.resolve_block_path(parent_decl.path)
    assert resolved_parent.tables[0].cell(0, 0).text == "Ready"
    print("PASS nested table anchored to real parent cell, stable after reopen")


def test_empty_real_cell_vs_missing_grid():
    doc = Document()
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Ready"
    # cell (0,1) is a REAL but empty cell -> still a declaration with an id/path
    empty_decl = table.cell(0, 1).declaration
    assert empty_decl.is_empty is True
    assert empty_decl.text == ""
    assert isinstance(empty_decl.declaration_id, int)
    assert empty_decl.path is not None
    print("PASS empty real cell keeps declaration id and path")


def _tbl_with_grid_before_and_vmerge():
    """Build a table with an omitted leading grid position and a 2-row vertical span."""
    xml = (
        f"<w:tbl {nsdecls('w')}>"
        "  <w:tblPr><w:tblW w:type='auto' w:w='0'/></w:tblPr>"
        "  <w:tblGrid><w:gridCol w:w='1000'/><w:gridCol w:w='1000'/></w:tblGrid>"
        # row 0 omits the first grid column (gridBefore=1), one normal cell at col 1
        "  <w:tr>"
        "    <w:trPr><w:gridBefore w:val='1'/></w:trPr>"
        "    <w:tc><w:tcPr><w:tcW w:type='dxa' w:w='1000'/></w:tcPr>"
        "      <w:p><w:r><w:t>A</w:t></w:r></w:p></w:tc>"
        "  </w:tr>"
        # row 1: vertical span restart at col 0 writing Ready, normal cell at col 1
        "  <w:tr>"
        "    <w:tc><w:tcPr><w:vMerge w:val='restart'/>"
        "        <w:tcW w:type='dxa' w:w='1000'/></w:tcPr>"
        "      <w:p><w:r><w:t>Ready</w:t></w:r></w:p></w:tc>"
        "    <w:tc><w:tcPr><w:tcW w:type='dxa' w:w='1000'/></w:tcPr>"
        "      <w:p><w:r><w:t>B</w:t></w:r></w:p></w:tc>"
        "  </w:tr>"
        # row 2: vertical continuation at col 0 (no own content), normal cell at col 1
        "  <w:tr>"
        "    <w:tc><w:tcPr><w:vMerge/>"
        "        <w:tcW w:type='dxa' w:w='1000'/></w:tcPr><w:p/></w:tc>"
        "    <w:tc><w:tcPr><w:tcW w:type='dxa' w:w='1000'/></w:tcPr>"
        "      <w:p><w:r><w:t>C</w:t></w:r></w:p></w:tc>"
        "  </w:tr>"
        "</w:tbl>"
    )
    return parse_xml(xml)


def test_omitted_grid_is_missing_not_neighbour():
    doc = Document()
    tbl_el = _tbl_with_grid_before_and_vmerge()
    doc._body._element.append(tbl_el)
    table = doc.tables[0]

    # row 0 col 0 is OMITTED -> missing, must not snap to the neighbour cell A
    missing = table.grid_position(0, 0)
    assert missing.state is GridState.MISSING
    assert missing.is_missing is True
    assert missing.declaration is None
    assert missing.cell is None

    neighbour = table.grid_position(0, 1)
    assert neighbour.state is GridState.OCCUPIED
    assert neighbour.declaration.text == "A"
    print("PASS omitted leading grid position reported missing, not attached to neighbour")

    # vertical 2-row span: one declaration, content Ready reported once
    decls = table.cell_declarations
    ready_decls = [d for d in decls if d.text == "Ready"]
    assert len(ready_decls) == 1

    span_top = table.grid_position(1, 0)
    span_bottom = table.grid_position(2, 0)
    assert span_top.state is GridState.OCCUPIED
    assert span_bottom.state is GridState.OCCUPIED
    assert span_top.declaration is span_bottom.declaration
    assert span_bottom.cell.text == "Ready"
    assert span_bottom.is_placeholder is True
    assert span_top.is_placeholder is False
    print("PASS two-row vertical span is one declaration; continuation maps to root")

    # full grid exposes both missing and occupied positions
    states = [(g.row_index, g.column_index, g.state.value) for g in table.iter_grid_positions()]
    assert (0, 0, "missing") in states
    assert (0, 1, "occupied") in states

    path = _tmp_doc()
    doc.save(path)
    reopened = Document(path)
    rtable = reopened.tables[0]
    assert rtable.grid_position(0, 0).state is GridState.MISSING
    assert rtable.grid_position(2, 0).declaration.text == "Ready"
    print("PASS missing/span results stable across save/reopen")


def test_path_roundtrip_nested_resolve_types():
    doc = Document()
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Ready"
    nested = table.cell(0, 1).add_table(rows=1, cols=1)
    nested.cell(0, 0).text = "Deep"

    cell_path = table.cell(0, 0).path
    nested_cell_path = nested.cell(0, 0).path

    path = _tmp_doc()
    doc.save(path)
    reopened = Document(path)

    from docx.table import _Cell

    assert isinstance(reopened.resolve_block_path(cell_path), _Cell)
    deep = reopened.resolve_block_path(nested_cell_path)
    assert deep.text == "Deep"
    # BlockPath.resolve classmethod entry point also works
    assert BlockPath(nested_cell_path.steps).resolve(reopened).text == "Deep"
    print("PASS BlockPath.resolve and document resolver agree")


def test_legacy_grid_access_still_works():
    doc = make_table_2x2_top_merged()
    table = doc.tables[0]
    # the repeated-grid placeholder access pattern must remain available
    assert table.cell(0, 0).text == "Ready"
    assert table.cell(0, 1).text == "Ready"  # same merged cell repeated
    assert table.cell(0, 0)._tc is table.cell(0, 1)._tc
    assert table.cell(0, 0).declaration is table.cell(0, 1).declaration
    assert table.cell(1, 0).text == "Ready"
    assert table.cell(1, 1).text == "Ready"
    print("PASS legacy repeated-grid cell() access unchanged")


if __name__ == "__main__":
    test_three_real_declarations()
    test_save_reopen_same_path()
    test_nested_table_from_real_parent_cell()
    test_empty_real_cell_vs_missing_grid()
    test_omitted_grid_is_missing_not_neighbour()
    test_path_roundtrip_nested_resolve_types()
    test_legacy_grid_access_still_works()
    print("\nALL CHECKS PASSED")


