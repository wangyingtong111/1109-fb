# pyright: reportPrivateUsage=false

"""Integration tests for fidelity-preserving block migration (`docx.blockcopy`).

These tests exercise the public :meth:`BlockItemContainer.add_block` entry point
against real documents built through the python-docx API (plus minimal OOXML for
hyperlink and bookmark constructs that have no public constructor).
"""

from __future__ import annotations

import io

import pytest

import docx
from docx.blockcopy import (
    BookmarkPolicy,
    PartMergePolicy,
    RelationshipNotFoundError,
)
from docx.blockcopy.result import BookmarkTargetStatus
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml.ns import nsmap, qn
from docx.oxml.parser import OxmlElement, parse_xml
from docx.table import Table
from docx.text.paragraph import Paragraph

from .unitutil.file import test_file


W_NS = nsmap["w"]
R_NS = nsmap["r"]


def _hyperlink_paragraph(document, text, url=None, anchor=None, rId=None):
    """Return a paragraph containing a single external or internal hyperlink."""
    paragraph = document.add_paragraph()
    part = document.part

    if rId is None:
        if url is not None:
            rId = part.relate_to(url, RT.HYPERLINK, is_external=True)
        else:
            rId = part.relate_to("#unused", RT.HYPERLINK, is_external=True)

    attrs = ""
    if url is not None:
        attrs += ' r:id="%s"' % rId
    if anchor is not None:
        attrs += ' w:anchor="%s"' % anchor

    hyperlink = parse_xml(
        '<w:hyperlink xmlns:w="%s" xmlns:r="%s"%s>'
        '<w:r><w:t>%s</w:t></w:r></w:hyperlink>' % (W_NS, R_NS, attrs, text)
    )
    paragraph._p.append(hyperlink)
    return paragraph, rId


def _bookmark(paragraph, name, bookmark_id):
    """Insert a bookmarkStart/bookmarkEnd pair around the paragraph's content."""
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(bookmark_id))
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(bookmark_id))
    paragraph._p.insert(0, start)
    paragraph._p.append(end)


def _reopen(document):
    """Round-trip a document through bytes to prove the package stays valid."""
    stream = io.BytesIO()
    document.save(stream)
    stream.seek(0)
    return docx.Document(stream)


class DescribeBlockCopy:
    """Behavior of `BlockItemContainer.add_block`."""

    def it_keeps_distinct_targets_for_same_named_rId(self):
        # -- target already has rId-named hyperlink A to a.test ---------------------
        target = docx.Document()
        target_para, target_rId = _hyperlink_paragraph(target, "A", url="http://a.test")

        # -- source has a *different* hyperlink B, same rId string, to b.test -------
        source = docx.Document()
        source_para, source_rId = _hyperlink_paragraph(source, "B", url="http://b.test")
        assert source_rId == target_rId

        block, result = target.add_block(source_para)

        # -- the copy lives under a freshly allocated rId, never the target's --------
        copied_hlink = block.hyperlinks[0]
        assert copied_hlink.address == "http://b.test"
        # the target's own link is untouched
        assert target.paragraphs[0].hyperlinks[0].address == "http://a.test"

        # -- source relationship identity is recorded for audit ---------------------
        migrated = result.external_hyperlinks
        assert len(migrated) == 1
        assert migrated[0].target_ref == "http://b.test"
        assert migrated[0].source_rId == source_rId
        assert migrated[0].target_rId != target_rId

        # -- survives repackaging and still resolves correctly ----------------------
        reopened = _reopen(target)
        addresses = [h.address for p in reopened.paragraphs for h in p.hyperlinks]
        assert addresses == ["http://a.test", "http://b.test"]

    def it_leaves_unreferenced_source_material_out_of_the_target_package(self):
        source = docx.Document()
        copied_para, _ = _hyperlink_paragraph(source, "copied", url="http://copied.test")
        _hyperlink_paragraph(source, "not-copied", url="http://left-behind.test")
        target = docx.Document()

        target.add_block(copied_para)
        reopened = _reopen(target)

        all_refs = [
            rel.target_ref for rel in reopened.part.rels.values() if rel.is_external
        ]
        assert "http://copied.test" in all_refs
        assert "http://left-behind.test" not in all_refs

    def it_preserves_normal_paragraph_by_paragraph_writing_alongside_block_copy(self):
        target = docx.Document()
        target.add_paragraph("plain paragraph")
        source = docx.Document()
        source_para, _ = _hyperlink_paragraph(source, "linked", url="http://x.test")

        target.add_block(source_para)
        target.add_paragraph("another plain paragraph")

        reopened = _reopen(target)
        assert [p.text for p in reopened.paragraphs] == [
            "plain paragraph",
            "linked",
            "another plain paragraph",
        ]

    def it_migrates_multiple_relationships_in_one_paragraph_and_their_nested_parts(self):
        source = docx.Document()
        para, first_rId = _hyperlink_paragraph(source, "one", url="http://one.test")
        # add a second hyperlink into the same paragraph
        second_rId = source.part.relate_to("http://two.test", RT.HYPERLINK, is_external=True)
        second = parse_xml(
            '<w:hyperlink xmlns:w="%s" xmlns:r="%s" r:id="%s">'
            '<w:r><w:t>two</w:t></w:r></w:hyperlink>' % (W_NS, R_NS, second_rId)
        )
        para._p.append(second)
        target = docx.Document()

        block, result = target.add_block(para)

        assert [h.address for h in block.hyperlinks] == ["http://one.test", "http://two.test"]
        assert {rel.target_ref for rel in result.external_hyperlinks} == {
            "http://one.test",
            "http://two.test",
        }
        # both source rIds, including the first, are accounted for distinctly
        assert {rel.source_rId for rel in result.relationships} == {first_rId, second_rId}

    def it_allocates_a_new_rId_when_the_source_rId_is_already_taken_in_target(self):
        source = docx.Document()
        source_para, source_rId = _hyperlink_paragraph(source, "src", url="http://src.test")

        target = docx.Document()
        # force the exact source rId to be occupied in the target by a different link
        target.part.load_rel(RT.HYPERLINK, "http://occupies-same-rid.test", source_rId, True)
        occupied = [source_rId]

        block, result = target.add_block(source_para)

        new_rId = result.relationships[0].target_rId
        assert new_rId not in occupied
        assert new_rId != source_rId
        # the migrated XML actually carries the new rId, never the stale source one
        hlink_element = block._p.xpath("//w:hyperlink")[0]
        assert hlink_element.get(qn("r:id")) == new_rId
        assert block.hyperlinks[0].address == "http://src.test"

        reopened = _reopen(target)
        addresses = [h.address for p in reopened.paragraphs for h in p.hyperlinks]
        assert "http://src.test" in addresses

    def it_carries_linked_nested_parts_through_and_keeps_the_package_readable(self):
        source = docx.Document()
        source.add_picture(test_file("monty-truth.png"))
        target = docx.Document()

        block, result = target.add_block(source.paragraphs[0])

        # the image part traveled across and is reachable from the target package
        image_parts = [p for p in result.parts if p.content_type.startswith("image/")]
        assert len(image_parts) == 1
        assert image_parts[0].source_partname == "/word/media/image1.png"

        # rId inside the drawing XML was rewritten to a relationship that resolves
        embedded_rIds = block._p.xpath("//@r:embed")
        assert embedded_rIds
        for rId in embedded_rIds:
            assert rId in target.part.rels
            assert target.part.rels[rId].target_part.partname == image_parts[0].target_partname

        # round-trip keeps the inline shape intact
        reopened = _reopen(target)
        assert len(reopened.inline_shapes) == 1

    def it_migrates_a_nested_xml_part_together_with_its_own_relationships(self):
        source = docx.Document()
        header = source.sections[0].header
        header.paragraphs[0].text = "header text"
        header_part = header.part
        # the nested part itself holds an external relationship that must travel too
        header_part.relate_to("http://nested.test", RT.HYPERLINK, is_external=True)

        header_rId = source.part.relate_to(header_part, RT.HEADER)
        para = source.add_paragraph()
        para._p.append(
            parse_xml(
                '<w:r xmlns:w="%s" xmlns:r="%s">'
                '<w:rPr><w:headerReference r:id="%s"/></w:rPr><w:t>x</w:t></w:r>'
                % (W_NS, R_NS, header_rId)
            )
        )
        target = docx.Document()

        _block, result = target.add_block(para)

        # the header part migrated and its own external hyperlink came with it
        migrated_header_parts = [
            p for p in result.parts if "header" in p.target_partname
        ]
        assert len(migrated_header_parts) == 1
        nested = [
            rel
            for rel in result.relationships
            if rel.is_external and rel.target_ref == "http://nested.test"
        ]
        assert len(nested) == 1

        # locate the migrated header part directly from the package
        migrated = next(
            part
            for part in target.part.package.iter_parts()
            if part.partname == migrated_header_parts[0].target_partname
        )
        nested_refs = [rel.target_ref for rel in migrated.rels.values() if rel.is_external]
        assert "http://nested.test" in nested_refs

        # the whole package still serializes and reopens
        reopened = _reopen(target)
        assert any("header" in p.partname for p in reopened.part.package.iter_parts())

    def it_reports_a_clear_source_and_location_for_an_unregistered_rId(self):
        source = docx.Document()
        para, _ = _hyperlink_paragraph(source, "dangling")
        # corrupt the XML so it points at an rId the source part never registered
        para._p.xpath("//w:hyperlink")[0].set(qn("r:id"), "rId999")
        target = docx.Document()
        target_para, good_rId = _hyperlink_paragraph(target, "kept", url="http://keep.test")

        with pytest.raises(RelationshipNotFoundError) as exc_info:
            target.add_block(para)

        error = exc_info.value
        assert error.rId == "rId999"
        assert error.source_partname == source.part.partname
        assert "hyperlink" in error.element_tag

        # -- target document and its own link remain fully readable -----------------
        reopened = _reopen(target)
        assert reopened.paragraphs[0].hyperlinks[0].address == "http://keep.test"
        assert good_rId in reopened.part.rels

    def it_leaves_the_target_package_untouched_when_validation_fails(self):
        source = docx.Document()
        # one good linked paragraph plus a corrupted one in the same document
        good_para, _ = _hyperlink_paragraph(source, "good", url="http://good.test")
        bad_para = source.add_paragraph()
        bad_hlink = parse_xml(
            '<w:hyperlink xmlns:w="%s" xmlns:r="%s" r:id="rId999">'
            '<w:r><w:t>bad</w:t></w:r></w:hyperlink>' % (W_NS, R_NS)
        )
        bad_para._p.append(bad_hlink)

        target = docx.Document()
        target_para, target_rId = _hyperlink_paragraph(target, "own", url="http://own.test")
        parts_before = sorted(p.partname for p in target.part.package.iter_parts())
        rels_before = dict(target.part.rels)

        with pytest.raises(RelationshipNotFoundError):
            target.add_block(bad_para)

        # no new parts, no new relationships, no stray content
        parts_after = sorted(p.partname for p in target.part.package.iter_parts())
        assert parts_after == parts_before
        assert set(target.part.rels) == set(rels_before)
        assert [p.text for p in target.paragraphs] == ["own"]
        assert target.part.rels[target_rId].target_ref == "http://own.test"

        # the same target still accepts a healthy migration afterwards
        target.add_block(good_para)
        reopened = _reopen(target)
        addresses = [h.address for p in reopened.paragraphs for h in p.hyperlinks]
        assert addresses == ["http://own.test", "http://good.test"]

    def it_rolls_back_everything_when_a_nested_migration_fails_midway(self, monkeypatch):
        source = docx.Document()
        source.add_picture(test_file("monty-truth.png"))
        target = docx.Document()

        parts_before = sorted(p.partname for p in target.part.package.iter_parts())
        rels_before = set(target.part.rels)
        image_parts_before = list(target.part.package.image_parts)

        from docx.blockcopy import engine as engine_module

        # force a failure only after some target-side mutations have already happened
        original_clone = engine_module.BlockMigrator._clone_part

        def failing_clone(self, source_part, target_package):
            cloned = original_clone(self, source_part, target_package)
            raise RuntimeError("simulated mid-migration failure")

        monkeypatch.setattr(engine_module.BlockMigrator, "_clone_part", failing_clone)

        with pytest.raises(RuntimeError):
            target.add_block(source.paragraphs[0])

        # the package graph is exactly as it was before the failed call
        assert sorted(p.partname for p in target.part.package.iter_parts()) == parts_before
        assert set(target.part.rels) == rels_before
        assert list(target.part.package.image_parts) == image_parts_before
        assert [p.text for p in target.paragraphs] == []

        # and it remains a valid, readable package
        reopened = _reopen(target)
        assert len(reopened.inline_shapes) == 0

    def it_reports_bookmark_reference_status_when_target_is_copied(self):
        source = docx.Document()
        bookmark_para = source.add_paragraph("bookmark destination")
        _bookmark(bookmark_para, "intro", 1)
        link_para, _ = _hyperlink_paragraph(source, "jump", anchor="intro")
        target = docx.Document()

        _block, result = target.add_block(link_para)

        refs = result.bookmark_references
        assert len(refs) == 1
        assert refs[0].anchor == "intro"
        assert refs[0].status is BookmarkTargetStatus.TARGET_OUTSIDE_SELECTION

        # now copy both blocks so the bookmark travels with the link
        target2 = docx.Document()
        target2.add_block(bookmark_para)
        _block, result2 = target2.add_block(link_para)
        assert result2.bookmark_references[0].status is BookmarkTargetStatus.TARGET_COPIED

    def it_renames_colliding_bookmarks_and_keeps_internal_links_resolvable(self):
        source = docx.Document()
        bookmark_para = source.add_paragraph("source destination")
        _bookmark(bookmark_para, "intro", 1)
        link_para, _ = _hyperlink_paragraph(source, "jump", anchor="intro")

        target = docx.Document()
        existing = target.add_paragraph("target destination")
        _bookmark(existing, "intro", 1)

        target.add_block(bookmark_para)
        block, _result = target.add_block(link_para)

        # the migrated anchor was rewritten away from the colliding name
        migrated_anchor = block._p.xpath("//w:hyperlink")[0].get(qn("w:anchor"))
        assert migrated_anchor != "intro"
        bookmark_names = [
            b.get(qn("w:name")) for b in target.part.element.iter(qn("w:bookmarkStart"))
        ]
        # every bookmark name in the target story is now unique
        assert len(bookmark_names) == len(set(bookmark_names))
        assert migrated_anchor in bookmark_names

    def it_can_keep_original_bookmark_names_under_the_keep_policy(self):
        source = docx.Document()
        bookmark_para = source.add_paragraph("source destination")
        _bookmark(bookmark_para, "intro", 1)
        target = docx.Document()
        existing = target.add_paragraph("target destination")
        _bookmark(existing, "intro", 1)

        target.add_block(bookmark_para, bookmark_policy=BookmarkPolicy.KEEP_NAME)

        names = [
            b.get(qn("w:name")) for b in target.part.element.iter(qn("w:bookmarkStart"))
        ]
        assert names.count("intro") == 2

    def it_deduplicates_identical_parts_only_when_the_merge_policy_requests_it(self):
        # two source documents referencing an identical image part
        image_path = test_file("monty-truth.png")
        source_one = docx.Document()
        source_one.add_picture(image_path)
        source_two = docx.Document()
        source_two.add_picture(image_path)

        source_block_one = source_one.paragraphs[0]
        source_block_two = source_two.paragraphs[0]

        # default policy: each source gets its own target part
        target_dup = docx.Document()
        _b, r1 = target_dup.add_block(source_block_one)
        _b, r2 = target_dup.add_block(source_block_two)
        dup_partnames = [
            p.target_partname
            for p in r1.parts + r2.parts
            if p.content_type.startswith("image/")
        ]
        assert len(dup_partnames) == 2
        assert len(set(dup_partnames)) == 2

        # merge policy: identical payloads converge onto one target part
        target_merge = docx.Document()
        migrator_policy = PartMergePolicy.MERGE_IDENTICAL
        _b, m1 = target_merge.add_block(
            source_block_one, part_merge_policy=migrator_policy
        )
        _b, m2 = target_merge.add_block(
            source_block_two, part_merge_policy=migrator_policy
        )
        merged = [p for p in m1.parts + m2.parts if p.content_type.startswith("image/")]
        reused = [p for p in merged if p.reused]
        assert len({p.target_partname for p in merged}) == 1
        assert len(reused) == 1

    def it_accepts_bare_elements_with_an_explicit_source_part(self):
        source = docx.Document()
        para, _ = _hyperlink_paragraph(source, "bare", url="http://bare.test")
        target = docx.Document()

        block, _result = target.add_block(para._p, source_part=para.part)

        assert isinstance(block, Paragraph)
        assert block.hyperlinks[0].address == "http://bare.test"

    def it_migrates_a_table_block(self):
        source = docx.Document()
        table = source.add_table(rows=1, cols=1)
        table.cell(0, 0).text = "cell content"
        target = docx.Document()

        block, _result = target.add_block(table)

        assert isinstance(block, Table)
        assert block.cell(0, 0).text == "cell content"
        reopened = _reopen(target)
        assert reopened.tables[0].cell(0, 0).text == "cell content"

    def it_supports_migrating_into_a_table_cell(self):
        source = docx.Document()
        source_para, _ = _hyperlink_paragraph(source, "in-cell", url="http://cell.test")
        target = docx.Document()
        target_table = target.add_table(rows=1, cols=1)
        cell = target_table.cell(0, 0)

        block, _result = cell.add_block(source_para)

        assert isinstance(block, Paragraph)
        assert cell.paragraphs[-1].hyperlinks[0].address == "http://cell.test"
        reopened = _reopen(target)
        assert reopened.tables[0].cell(0, 0).paragraphs[-1].hyperlinks[0].address == (
            "http://cell.test"
        )

    def it_preserves_the_body_section_properties_when_inserting(self):
        source = docx.Document()
        source_para, _ = _hyperlink_paragraph(source, "after-sect", url="http://s.test")
        target = docx.Document()
        target.add_paragraph("existing")
        sectPr_before = target.part.element.body.sectPr

        target.add_block(source_para)

        body = target.part.element.body
        # sectPr remains the last child of the body
        assert body.xpath("./*[last()]")[0] is body.sectPr
        assert body.sectPr is sectPr_before
        assert [p.text for p in target.paragraphs] == ["existing", "after-sect"]

    def it_requires_a_source_part_for_bare_elements(self):
        source = docx.Document()
        para = source.add_paragraph("x")
        target = docx.Document()

        with pytest.raises(ValueError):
            target.add_block(para._p)
