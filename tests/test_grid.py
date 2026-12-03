# pyright: reportPrivateUsage=false

"""Test suite for the stable, re-readable table structure in :mod:`docx.grid`."""

from __future__ import annotations

import pathlib

import pytest

from docx import Document
from docx.grid import (
    STEP_CELL,
    STEP_NESTED_TABLE,
    STEP_ROW,
    STEP_TABLE,
    BlockPath,
    GridState,
)
from docx.oxml.ns import nsdecls
from docx.oxml.parser import parse_xml
from docx.table import Table, _Cell


@pytest.fixture
def docx_path() -> pathlib.Path:
    """Writable directory for round-trip documents.

    Uses a workspace-local scratch directory so the suite does not depend on the
    platform temp directory (which some sandboxes make read-only or fail to clean up).
    """
    path = pathlib.Path(__file__).resolve().parent.parent / "_grid_scratch"
    path.mkdir(exist_ok=True)
    return path


def _merged_2x2_document() -> Document:
    """Top row: left two grid columns merged into one physical cell writing 'Ready'.

    Bottom row: two independent physical cells, each also writing 'Ready'.
    """
    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "Ready"
    table.cell(1, 0).text = "Ready"
    table.cell(1, 1).text = "Ready"
    return doc


def _grid_before_vmerge_tbl():
    xml = (
        f"<w:tbl {nsdecls('w')}>"
        "  <w:tblPr><w:tblW w:type='auto' w:w='0'/></w:tblPr>"
        "  <w:tblGrid><w:gridCol w:w='1000'/><w:gridCol w:w='1000'/></w:tblGrid>"
        "  <w:tr>"
        "    <w:trPr><w:gridBefore w:val='1'/></w:trPr>"
        "    <w:tc><w:tcPr><w:tcW w:type='dxa' w:w='1000'/></w:tcPr>"
        "      <w:p><w:r><w:t>A</w:t></w:r></w:p></w:tc>"
        "  </w:tr>"
        "  <w:tr>"
        "    <w:tc><w:tcPr><w:vMerge w:val='restart'/>"
        "        <w:tcW w:type='dxa' w:w='1000'/></w:tcPr>"
        "      <w:p><w:r><w:t>Ready</w:t></w:r></w:p></w:tc>"
        "    <w:tc><w:tcPr><w:tcW w:type='dxa' w:w='1000'/></w:tcPr>"
        "      <w:p><w:r><w:t>B</w:t></w:r></w:p></w:tc>"
        "  </w:tr>"
        "  <w:tr>"
        "    <w:tc><w:tcPr><w:vMerge/>"
        "        <w:tcW w:type='dxa' w:w='1000'/></w:tcPr><w:p/></w:tc>"
        "    <w:tc><w:tcPr><w:tcW w:type='dxa' w:w='1000'/></w:tcPr>"
        "      <w:p><w:r><w:t>C</w:t></w:r></w:p></w:tc>"
        "  </w:tr>"
        "</w:tbl>"
    )
    return parse_xml(xml)


class DescribeCellDeclarations:
    def it_reports_each_real_cell_once(self):
        table = _merged_2x2_document().tables[0]

        declarations = table.cell_declarations

        assert len(declarations) == 3
        assert [d.text for d in declarations] == ["Ready", "Ready", "Ready"]
        assert len({d.path for d in declarations}) == 3

    def it_maps_a_merged_cell_to_one_declaration_across_grid_positions(self):
        table = _merged_2x2_document().tables[0]

        top_left = table.grid_position(0, 0)
        top_right = table.grid_position(0, 1)

        assert top_left.state is GridState.OCCUPIED
        assert top_right.state is GridState.OCCUPIED
        assert top_left.declaration is top_right.declaration
        assert top_right.is_placeholder is True
        assert top_left.is_placeholder is False

    def it_keeps_identical_text_cells_as_independent_declarations(self):
        table = _merged_2x2_document().tables[0]

        bottom_left = table.grid_position(1, 0)
        bottom_right = table.grid_position(1, 1)

        assert bottom_left.declaration is not bottom_right.declaration
        assert bottom_left.path != bottom_right.path

    def it_treats_an_empty_real_cell_as_a_valid_declaration(self):
        doc = Document()
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Ready"

        empty = table.cell(0, 1).declaration

        assert empty.is_empty is True
        assert empty.text == ""
        assert isinstance(empty.declaration_id, int)

    def it_reports_the_real_column_and_row_range_of_a_declaration(self):
        doc = Document()
        doc._body._element.append(_grid_before_vmerge_tbl())
        table = doc.tables[0]

        ready = next(d for d in table.cell_declarations if d.text == "Ready")

        assert ready.column_span == (0, 1)
        assert ready.row_span == (1, 3)  # vertical span covers rows 1 and 2

        merged_top = _merged_2x2_document().tables[0].grid_position(0, 1)
        assert merged_top.column_span == (0, 2)
        assert merged_top.physical_cell._tc is merged_top.cell._tc


class DescribeGridPositions:
    def it_marks_an_omitted_leading_grid_position_missing(self):
        doc = Document()
        doc._body._element.append(_grid_before_vmerge_tbl())
        table = doc.tables[0]

        missing = table.grid_position(0, 0)
        neighbour = table.grid_position(0, 1)

        assert missing.state is GridState.MISSING
        assert missing.is_missing is True
        assert missing.declaration is None
        assert missing.cell is None
        assert neighbour.state is GridState.OCCUPIED
        assert neighbour.declaration.text == "A"

    def it_resolves_a_vertical_span_to_its_single_root_declaration(self):
        doc = Document()
        doc._body._element.append(_grid_before_vmerge_tbl())
        table = doc.tables[0]

        top = table.grid_position(1, 0)
        bottom = table.grid_position(2, 0)

        assert top.declaration is bottom.declaration
        assert bottom.cell.text == "Ready"
        assert bottom.is_placeholder is True
        assert len([d for d in table.cell_declarations if d.text == "Ready"]) == 1

    def it_enumerates_the_full_layout_grid_including_missing_positions(self):
        doc = Document()
        doc._body._element.append(_grid_before_vmerge_tbl())
        table = doc.tables[0]

        states = {(g.row_index, g.column_index): g.state for g in table.iter_grid_positions()}

        assert states[(0, 0)] is GridState.MISSING
        assert states[(0, 1)] is GridState.OCCUPIED
        assert len(states) == 6

    def it_raises_index_error_outside_the_grid(self):
        table = _merged_2x2_document().tables[0]
        with pytest.raises(IndexError):
            table.grid_position(5, 0)


class DescribeBlockPaths:
    def it_builds_a_structural_path_for_a_cell(self):
        table = _merged_2x2_document().tables[0]

        path = table.cell(1, 1).path

        assert path.steps == (
            (STEP_TABLE, 0),
            (STEP_ROW, 1),
            (STEP_CELL, 1),
        )
        assert str(path) == "table[0]/row[1]/cell[1]"

    def it_anchors_a_nested_table_to_its_real_parent_cell(self):
        doc = Document()
        table = doc.add_table(rows=1, cols=1)
        parent_cell = table.cell(0, 0)
        nested = parent_cell.add_table(rows=1, cols=1)
        nested.cell(0, 0).text = "Ready"

        nested_path = nested.cell(0, 0).path

        assert nested_path.steps[:-3] == parent_cell.path.steps
        assert (STEP_NESTED_TABLE, 0) in nested_path.steps
        assert parent_cell.table_path(0).steps == parent_cell.path.steps + (
            (STEP_NESTED_TABLE, 0),
        )

    def it_resolves_paths_back_to_the_same_material_after_reopen(self, docx_path):
        doc = _merged_2x2_document()
        table = doc.tables[0]
        paths = [d.path for d in table.cell_declarations]
        filename = str(docx_path / "roundtrip.docx")
        doc.save(filename)

        reopened = Document(filename)

        assert [d.path for d in reopened.tables[0].cell_declarations] == paths
        for path in paths:
            resolved = reopened.resolve_block_path(path)
            assert isinstance(resolved, _Cell)
            assert resolved.text == "Ready"

    def it_resolves_a_nested_cell_path_after_reopen(self, docx_path):
        doc = Document()
        table = doc.add_table(rows=1, cols=1)
        nested = table.cell(0, 0).add_table(rows=1, cols=1)
        nested.cell(0, 0).text = "Deep"
        nested_path = nested.cell(0, 0).path
        filename = str(docx_path / "nested.docx")
        doc.save(filename)

        reopened = Document(filename)

        assert reopened.resolve_block_path(nested_path).text == "Deep"
        assert BlockPath(nested_path.steps).resolve(reopened).text == "Deep"

    def it_raises_lookup_error_for_an_unresolvable_path(self):
        doc = _merged_2x2_document()
        bogus = BlockPath(((STEP_TABLE, 9),))
        with pytest.raises(LookupError):
            doc.resolve_block_path(bogus)


class DescribeLegacyGridAccess:
    def it_keeps_the_repeated_grid_cell_access_working(self):
        table = _merged_2x2_document().tables[0]

        assert table.cell(0, 0)._tc is table.cell(0, 1)._tc
        assert table.cell(0, 0).declaration is table.cell(0, 1).declaration
        assert table.cell(1, 0)._tc is not table.cell(1, 1)._tc

    def it_exposes_the_table_from_a_cell(self):
        table = _merged_2x2_document().tables[0]
        assert isinstance(table.cell(0, 0).table, Table)


