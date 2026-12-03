"""Regression checks that do not rely on the pyparsing-based CXML test helper."""

from __future__ import annotations

from docx import Document
from docx.oxml.ns import nsdecls
from docx.oxml.parser import parse_xml


def _row(xml: str):
    tbl = parse_xml(f"<w:tbl {nsdecls('w')}><w:tblGrid/>" + xml + "</w:tbl>")
    return tbl.tr_lst[0]


def test_tc_at_grid_offset_uniform():
    tr = _row("<w:tr><w:tc/><w:tc/><w:tc/></w:tr>")
    assert tr.tc_at_grid_offset(0) is tr.tc_lst[0]
    assert tr.tc_at_grid_offset(2) is tr.tc_lst[2]
    try:
        tr.tc_at_grid_offset(3)
    except ValueError as e:
        assert "grid_offset=3" in str(e)
    else:
        raise AssertionError("expected ValueError")
    print("PASS tc_at_grid_offset uniform + out-of-range")


def test_tc_at_grid_offset_span_only_start_offsets():
    tr = _row(
        "<w:tr><w:tc><w:tcPr><w:gridSpan w:val='2'/></w:tcPr></w:tc>"
        "<w:tc/></w:tr>"
    )
    # starting offset 0 -> spanning cell; offset 1 is inside span -> no start there
    assert tr.tc_at_grid_offset(0) is tr.tc_lst[0]
    assert tr.tc_at_grid_offset(2) is tr.tc_lst[1]
    try:
        tr.tc_at_grid_offset(1)
    except ValueError:
        pass
    else:
        raise AssertionError("interior span offset must not be a cell start")
    print("PASS tc_at_grid_offset keeps start-offset-only contract")


def test_tc_covering_grid_offset():
    tr = _row(
        "<w:tr><w:trPr><w:gridBefore w:val='1'/></w:trPr>"
        "<w:tc><w:tcPr><w:gridSpan w:val='2'/></w:tcPr></w:tc></w:tr>"
    )
    assert tr.tc_covering_grid_offset(0) is None  # omitted leading position
    assert tr.tc_covering_grid_offset(1) is tr.tc_lst[0]
    assert tr.tc_covering_grid_offset(2) is tr.tc_lst[0]  # inside span
    assert tr.tc_covering_grid_offset(3) is None  # beyond populated width
    print("PASS tc_covering_grid_offset handles omit + span interior")


def test_merge_still_works():
    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    merged = table.cell(0, 0).merge(table.cell(1, 1))
    assert merged.grid_span == 2
    # merged region maps all four grid positions to one declaration
    decls = table.cell_declarations
    assert len(decls) == 1
    print("PASS rectangular merge still functions; one declaration remains")


def test_row_cells_and_columns_unchanged():
    doc = Document()
    table = doc.add_table(rows=2, cols=3)
    for r in range(2):
        for c in range(3):
            table.cell(r, c).text = f"{r}{c}"
    assert [c.text for c in table.rows[0].cells] == ["00", "01", "02"]
    assert [c.text for c in table.column_cells(1)] == ["01", "11"]
    assert len(table.columns) == 3
    print("PASS existing rows/columns/cells access unchanged")


if __name__ == "__main__":
    test_tc_at_grid_offset_uniform()
    test_tc_at_grid_offset_span_only_start_offsets()
    test_tc_covering_grid_offset()
    test_merge_still_works()
    test_row_cells_and_columns_unchanged()
    print("\nREGRESSION CHECKS PASSED")
