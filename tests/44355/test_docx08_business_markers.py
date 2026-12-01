"""Acceptance coverage for task docx-08: per-instance business markers.

The same local image bytes are embedded more than once.  Package content reuse keeps a
single image part/byte blob, while each occurrence (its ``wp:docPr`` drawing node) gets
its own business marker, per-occurrence description, material sequence and source.

These tests replay the full prompt scenario: A/B insertion and independent update,
shared bytes, delete isolation, marked-paragraph copy with source choice, stable
lookup across position shifts and reload, and cross-document append with colliding
marker names. Everything is in-memory and the minimal PNG is synthesized locally.
"""

from __future__ import annotations

import copy
import io
import struct
import zlib
import zipfile

import pytest

from docx import Document
from docx.exceptions import MarkerAmbiguousError
from docx.oxml.ns import qn
from docx.picture_markers import MARKER_POLICY_STRIP
from docx.shape import InlineShape


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data))
    )


@pytest.fixture(scope="module")
def png_bytes() -> bytes:
    """A minimal valid 1x1 RGB PNG, synthesized locally (no external fixture)."""
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
        + _chunk(b"IEND", b"")
    )


def _package_bytes(doc: Document) -> bytes:
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def _roundtrip(doc: Document) -> tuple[Document, bytes]:
    """Save `doc` to bytes and reopen it; return (reopened document, package bytes)."""
    data = _package_bytes(doc)
    return Document(io.BytesIO(data)), data


def _media_entries(package_bytes: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(package_bytes)) as zf:
        return [name for name in zf.namelist() if name.startswith("word/media/")]


def _document_xml(package_bytes: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(package_bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def _paragraph_element(shape: InlineShape):
    element = shape._inline
    while element is not None and element.tag != qn("w:p"):
        element = element.getparent()
    return element


class DescribeBusinessMarkerCore:
    def it_updates_only_b_and_keeps_one_shared_image_byte(self, png_bytes):
        doc = Document()
        material_a = doc.add_picture(
            io.BytesIO(png_bytes), marker="A", note="initial", material_index=1
        )
        material_b = doc.add_picture(
            io.BytesIO(png_bytes), marker="B", note="initial", material_index=2
        )

        # Both occurrences share the exact same relationship id and image part.
        r_id_a = material_a._inline.xpath(".//a:blip")[0].get(qn("r:embed"))
        r_id_b = material_b._inline.xpath(".//a:blip")[0].get(qn("r:embed"))
        assert r_id_a == r_id_b
        assert len(doc.part.package.image_parts) == 1

        # Only B's description changes.
        material_b.note = "ready"
        assert material_a.note == "initial"
        assert doc.picture_markers.get("B").note == "ready"

        reopened, package_bytes = _roundtrip(doc)
        record_a = reopened.picture_markers.get("A")
        record_b = reopened.picture_markers.get("B")

        assert record_a.marker == "A"
        assert record_a.note == "initial"
        assert record_b.marker == "B"
        assert record_b.note == "ready"
        assert reopened.picture_markers.by_material_index(2).note == "ready"
        assert reopened.picture_markers.by_material_index(1).marker == "A"

        # Export still contains a single shared image binary.
        assert _media_entries(package_bytes) == ["word/media/image1.png"]
        records = reopened.picture_markers.records
        assert [(r.marker, r.note, r.material_index) for r in records] == [
            ("A", "initial", 1),
            ("B", "ready", 2),
        ]
        assert len({r.image_partname for r in records}) == 1
        assert all(r.image_partname == "/word/media/image1.png" for r in records)

    def it_returns_missing_for_unknown_marker_but_reads_other_instance(self, png_bytes):
        doc = Document()
        first = doc.add_picture(
            io.BytesIO(png_bytes), marker="A", note="initial", material_index=1
        )
        second = doc.add_picture(
            io.BytesIO(png_bytes), marker="B", note="initial", material_index=2
        )
        second.note = "ready"

        # A registered location that no longer exists (first occurrence deleted).
        first_paragraph = _paragraph_element(first)
        first_paragraph.getparent().remove(first_paragraph)

        assert doc.picture_markers.get("A") is None
        assert doc.picture_markers.get("does-not-exist") is None
        assert doc.picture_markers.by_material_index(1) is None
        assert doc.picture_markers.get("B").note == "ready"

        reopened, package_bytes = _roundtrip(doc)
        assert reopened.picture_markers.get("A") is None
        assert reopened.picture_markers.get("B").note == "ready"
        assert _media_entries(package_bytes) == ["word/media/image1.png"]

    def it_keeps_delete_of_first_isolated_from_second_reference(self, png_bytes):
        doc = Document()
        first = doc.add_picture(io.BytesIO(png_bytes), marker="A", material_index=1)
        second = doc.add_picture(io.BytesIO(png_bytes), marker="B", material_index=2)

        _paragraph_element(first).getparent().remove(_paragraph_element(first))

        # The remaining reference still resolves to the shared image bytes.
        remaining = doc.picture_markers.get("B")
        blip = remaining._inline.xpath(".//a:blip")[0]
        image_part = doc.part.rels[blip.get(qn("r:embed"))].target_part
        assert image_part.blob == png_bytes
        assert second.instance_id == remaining.instance_id

        reopened, package_bytes = _roundtrip(doc)
        assert len(reopened.inline_shapes) == 1
        assert reopened.picture_markers.get("B") is not None
        assert _media_entries(package_bytes) == ["word/media/image1.png"]


class DescribeParagraphCopyAndAppend:
    def it_copies_marked_paragraph_preserving_source_with_independent_identity(
        self, png_bytes
    ):
        doc = Document()
        original = doc.add_picture(
            io.BytesIO(png_bytes), marker="A", note="initial", material_index=1
        )
        source_paragraph = doc.paragraphs[0]

        copied_paragraph = source_paragraph.copy()
        copied_shape = InlineShape(copied_paragraph._p.xpath(".//wp:inline")[0])

        # Business source/description lineage is preserved...
        assert copied_shape.marker == "A"
        assert copied_shape.marker_source == original.marker_source
        assert copied_shape.note == "initial"
        # ...but the new instance has its own stable position identity and index.
        assert copied_shape.instance_id != original.instance_id
        assert copied_shape._inline.docPr.id != original._inline.docPr.id
        assert copied_shape.material_index == 2

        copied_shape.note = "copied-note"
        assert original.note == "initial"

        # Same marker name now has two instances; plain lookup is ambiguous and must not
        # silently hit the wrong one.
        with pytest.raises(MarkerAmbiguousError):
            doc.picture_markers.get("A")
        assert doc.picture_markers.get(instance_id=original.instance_id).note == "initial"
        assert (
            doc.picture_markers.get(instance_id=copied_shape.instance_id).note
            == "copied-note"
        )
        assert doc.picture_markers.by_material_index(2).note == "copied-note"

        reopened, _ = _roundtrip(doc)
        assert len(reopened.picture_markers.get_all("A")) == 2
        assert reopened.picture_markers.by_material_index(1).note == "initial"
        assert reopened.picture_markers.by_material_index(2).note == "copied-note"
        uids = {shape.instance_id for shape in reopened.picture_markers.get_all("A")}
        assert len(uids) == 2

    def it_can_strip_business_markers_from_a_copy(self, png_bytes):
        doc = Document()
        doc.add_picture(io.BytesIO(png_bytes), marker="S", note="s", material_index=1)

        stripped = doc.paragraphs[0].copy(marker_policy=MARKER_POLICY_STRIP)
        stripped_shape = InlineShape(stripped._p.xpath(".//wp:inline")[0])

        assert stripped_shape.is_business_marked is False
        assert len(doc.picture_markers) == 1
        assert len(doc.inline_shapes) == 2

        reopened, _ = _roundtrip(doc)
        assert len(reopened.picture_markers) == 1
        assert len(reopened.inline_shapes) == 2

    def it_copy_of_unmarked_paragraph_stays_unmarked(self, png_bytes):
        doc = Document()
        doc.add_picture(io.BytesIO(png_bytes))

        copied = doc.paragraphs[0].copy()
        copied_shape = InlineShape(copied._p.xpath(".//wp:inline")[0])

        assert copied_shape.is_business_marked is False
        assert copied_shape.marker is None
        assert len(doc.picture_markers) == 0
        assert len(doc.inline_shapes) == 2

    def it_appends_foreign_paragraph_with_colliding_marker_and_source_disambiguation(
        self, png_bytes
    ):
        formal = Document()
        formal.add_picture(
            io.BytesIO(png_bytes), marker="A", note="initial", material_index=1, source="main"
        )
        b_main = formal.add_picture(
            io.BytesIO(png_bytes), marker="B", note="initial", material_index=2, source="main"
        )
        b_main.note = "ready"

        other_document = Document()
        other_document.add_picture(
            io.BytesIO(png_bytes),
            marker="B",
            note="appendix-from-other",
            source="other-doc",
        )
        foreign_paragraph = other_document.paragraphs[0]

        formal.append_paragraph_from(foreign_paragraph, source="supplement-batch")

        records = formal.picture_markers.records
        assert [(r.marker, r.note, r.material_index, r.source) for r in records] == [
            ("A", "initial", 1, "main"),
            ("B", "ready", 2, "main"),
            ("B", "appendix-from-other", 3, "supplement-batch"),
        ]
        # The imported same bytes still share the one package image part.
        assert len(formal.part.package.image_parts) == 1
        assert len({r.image_partname for r in records}) == 1

        old_b = formal.picture_markers.get("B", source="main")
        new_b = formal.picture_markers.get("B", source="supplement-batch")
        assert old_b.note == "ready"
        assert old_b.material_index == 2
        assert new_b.note == "appendix-from-other"
        assert new_b.material_index == 3
        assert new_b.instance_id != old_b.instance_id

        reopened, package_bytes = _roundtrip(formal)
        assert _media_entries(package_bytes) == ["word/media/image1.png"]
        reread = reopened.picture_markers.records
        assert [(r.marker, r.note, r.material_index, r.source) for r in reread] == [
            ("A", "initial", 1, "main"),
            ("B", "ready", 2, "main"),
            ("B", "appendix-from-other", 3, "supplement-batch"),
        ]
        # Existing two references identified by old indices; third by new record.
        assert reopened.picture_markers.by_material_index(1).marker == "A"
        assert reopened.picture_markers.by_material_index(2).note == "ready"
        third = reopened.picture_markers.by_material_index(3)
        assert third.marker == "B"
        assert third.source == "supplement-batch"
        assert reopened.picture_markers.by_instance_id(third.instance_id) is not None


class DescribeStableLocationAcrossPositionChanges:
    def it_distinguishes_two_pictures_sharing_one_paragraph(self, png_bytes):
        doc = Document()
        paragraph = doc.add_paragraph("材料：")
        first = paragraph.add_run().add_picture(
            io.BytesIO(png_bytes), marker="A", note="initial", material_index=1
        )
        paragraph.add_run(" / ")
        second = paragraph.add_run().add_picture(
            io.BytesIO(png_bytes), marker="B", note="initial", material_index=2
        )

        # Same paragraph, different in-paragraph runs/positions, distinct markers.
        assert first._inline.getparent() is not second._inline.getparent()
        assert doc.picture_markers.get("A").note == "initial"
        second.note = "ready"

        reopened, package_bytes = _roundtrip(doc)
        assert reopened.picture_markers.get("A").note == "initial"
        assert reopened.picture_markers.get("B").note == "ready"
        assert len(reopened.paragraphs[0].runs) >= 3
        assert _media_entries(package_bytes) == ["word/media/image1.png"]

    def it_locates_old_b_by_business_identity_after_pictures_inserted_before(
        self, png_bytes
    ):
        doc = Document()
        doc.add_picture(io.BytesIO(png_bytes), marker="A", note="initial", material_index=1)
        b = doc.add_picture(
            io.BytesIO(png_bytes), marker="B", note="initial", material_index=2
        )
        saved_b_uid = b.instance_id
        saved_b_index = b.material_index

        reopened, _ = _roundtrip(doc)
        located = reopened.picture_markers.by_material_index(saved_b_index)
        assert located.instance_id == saved_b_uid

        first_paragraph = reopened.paragraphs[0]

        # A new marked same-byte picture is inserted before the original first image.
        marked_before = first_paragraph.insert_paragraph_before()
        marked_before.add_run().add_picture(
            io.BytesIO(png_bytes), marker="C", note="new", material_index=3
        )
        # A second same-byte picture arrives through the legacy run entry (no marker).
        unmarked_before = first_paragraph.insert_paragraph_before()
        unmarked_before.add_run().add_picture(io.BytesIO(png_bytes))

        records = reopened.picture_markers.records
        assert [r.marker for r in records] == ["C", "A", "B"]
        positions = {r.marker: r.position for r in records}
        assert positions["C"] < positions["A"] < positions["B"]

        # Continuing to edit old B targets the original business instance, not a
        # positional index captured at save time.
        old_b = reopened.picture_markers.by_material_index(saved_b_index)
        assert old_b.instance_id == saved_b_uid
        assert old_b.marker == "B"
        old_b.note = "ready"

        final, package_bytes = _roundtrip(reopened)
        assert final.picture_markers.by_material_index(1).note == "initial"
        assert final.picture_markers.by_material_index(2).note == "ready"
        assert final.picture_markers.by_material_index(3).note == "new"
        assert _media_entries(package_bytes) == ["word/media/image1.png"]


class DescribeBackwardCompatibilityAndReadInterface:
    def it_accepts_business_marker_alias_and_assigns_sequence(self, png_bytes):
        doc = Document()
        first = doc.add_picture(io.BytesIO(png_bytes), business_marker="X", note="x")
        second = doc.add_picture(
            io.BytesIO(png_bytes), marker="Y", note="y"
        )

        assert first.business_marker == "X"
        assert first.marker == "X"
        assert first.material_index == 1
        assert second.material_index == 2
        assert doc.picture_markers.get(business_marker="X").note == "x"
        assert doc.picture_markers.get("Y").note == "y"

        reopened, _ = _roundtrip(doc)
        assert reopened.picture_markers.get(business_marker="X").material_index == 1
        assert reopened.picture_markers.get("Y").material_index == 2

    def it_keeps_unmarked_insertions_unchanged(self, png_bytes):
        doc = Document()
        shape = doc.add_picture(io.BytesIO(png_bytes))
        assert isinstance(shape, InlineShape)
        assert shape.marker is None
        assert shape.instance_id is None
        assert len(doc.picture_markers) == 0

        paragraph = doc.add_paragraph()
        run_shape = paragraph.add_run().add_picture(io.BytesIO(png_bytes))
        assert run_shape.marker is None

        package_bytes = _package_bytes(doc)
        assert "gsb:" not in _document_xml(package_bytes)

        reopened = Document(io.BytesIO(package_bytes))
        assert len(reopened.inline_shapes) == 2
        assert len(reopened.picture_markers) == 0

    def it_shares_one_read_interface_between_preview_and_formal(self, png_bytes):
        formal = Document()
        formal.add_picture(
            io.BytesIO(png_bytes), marker="A", note="initial", material_index=1
        )
        formal.add_picture(
            io.BytesIO(png_bytes), marker="B", note="ready", material_index=2
        )
        package_bytes = _package_bytes(formal)

        archive_preview = Document(io.BytesIO(package_bytes))
        formal_illustration = Document(io.BytesIO(package_bytes))

        preview_records = archive_preview.picture_markers.records
        formal_records = formal_illustration.picture_markers.records
        assert [r.material_index for r in preview_records] == [1, 2]
        assert [r.material_index for r in formal_records] == [1, 2]
        assert [r.note for r in preview_records] == [r.note for r in formal_records]
        assert [r.marker for r in preview_records] == ["A", "B"]

    def it_reconciles_raw_deepcopied_duplicate_identities(self, png_bytes):
        doc = Document()
        original = doc.add_picture(
            io.BytesIO(png_bytes), marker="A", note="initial", material_index=1
        )
        source_paragraph = doc.paragraphs[0]

        clone_element = copy.deepcopy(source_paragraph._p)
        source_paragraph._p.addnext(clone_element)
        clone_shape = InlineShape(clone_element.xpath(".//wp:inline")[0])
        assert clone_shape.instance_id == original.instance_id

        changed = doc.picture_markers.reconcile_identities()
        assert changed

        copies = doc.picture_markers.get_all("A")
        assert len(copies) == 2
        assert len({shape.instance_id for shape in copies}) == 2
        assert len({shape._inline.docPr.id for shape in copies}) == 2
