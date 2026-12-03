"""Test suite for document merging in the `docx.merge` module."""

from __future__ import annotations

import io

import pytest

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.merge import (
    MergeReport,
    MissingBaseStyleError,
    StyleConflictPolicy,
    merge_documents,
)


def _doc_with_notice(bold, base=None):
    """Return a new document defining a "Notice" paragraph style and one paragraph
    using it."""
    document = Document()
    notice = document.styles.add_style("Notice", WD_STYLE_TYPE.PARAGRAPH)
    notice.font.bold = bold
    if base is not None:
        notice.base_style = document.styles[base]
    document.add_paragraph("styled with Notice", style="Notice")
    return document


def _style_by_id(document, style_id):
    return next(s for s in document.styles if s.style_id == style_id)


def _roundtrip(document):
    stream = io.BytesIO()
    document.save(stream)
    stream.seek(0)
    return Document(stream)


class DescribeMerge:
    """Integration tests for `Document.merge()` / `merge_documents()`."""

    def it_keeps_conflicting_styles_distinct_by_default(self):
        target = _doc_with_notice(bold=False)
        source = _doc_with_notice(bold=True)

        report = target.merge(source)

        (imported_id,) = report.imported_style_ids
        assert imported_id != "Notice"
        # -- pre-existing style and its references are not rewritten --
        assert target.paragraphs[0].style.style_id == "Notice"
        assert target.styles["Notice"].font.bold is not True
        # -- merged paragraph points at the imported definition and stays bold --
        merged = target.paragraphs[1]
        assert merged.style.style_id == imported_id
        assert merged.style.font.bold is True
        assert report.style_id_map["Notice"] == imported_id

    def it_resolves_distinct_definitions_after_save_and_reopen(self):
        target = _doc_with_notice(bold=False)
        source = _doc_with_notice(bold=True)
        report = target.merge(source)
        (imported_id,) = report.imported_style_ids

        reopened = _roundtrip(target)

        assert reopened.paragraphs[0].style.style_id == "Notice"
        assert reopened.paragraphs[1].style.style_id == imported_id
        assert _style_by_id(reopened, "Notice").font.bold is not True
        assert _style_by_id(reopened, imported_id).font.bold is True

    def it_reuses_equivalent_styles_only_when_policy_allows(self):
        target = _doc_with_notice(bold=True)
        source = _doc_with_notice(bold=True)
        style_count = len(target.styles)

        report = target.merge(source, policy=StyleConflictPolicy.REUSE_EQUIVALENT)

        assert len(target.styles) == style_count
        assert report.imported_style_ids == ()
        assert report.reused_style_ids == ("Notice",)
        assert target.paragraphs[1].style.style_id == "Notice"

    def it_preserves_equivalent_styles_when_policy_not_declared(self):
        target = _doc_with_notice(bold=True)
        source = _doc_with_notice(bold=True)
        style_count = len(target.styles)

        report = target.merge(source)

        assert len(target.styles) == style_count + 1
        (imported_id,) = report.imported_style_ids
        assert target.paragraphs[1].style.style_id == imported_id

    def it_reuses_the_prior_import_when_merging_the_same_source_again(self):
        target = _doc_with_notice(bold=False)
        source = _doc_with_notice(bold=True)
        first = target.merge(source)
        style_count = len(target.styles)

        second = target.merge(source)

        assert len(target.styles) == style_count
        assert second.imported_style_ids == ()
        assert second.reused_style_ids == first.imported_style_ids
        assert second.style_id_map == first.style_id_map
        merged_ids = {p.style.style_id for p in target.paragraphs[1:]}
        assert merged_ids == set(first.imported_style_ids)

    def it_migrates_paragraphs_sharing_a_source_style_to_a_single_definition(self):
        target = _doc_with_notice(bold=False)
        source = _doc_with_notice(bold=True)
        source.add_paragraph("second", style="Notice")
        source.add_paragraph("third", style="Notice")
        style_count = len(target.styles)

        report = target.merge(source)

        assert len(target.styles) == style_count + 1
        (imported_id,) = report.imported_style_ids
        merged_ids = [p.style.style_id for p in target.paragraphs[1:]]
        assert merged_ids == [imported_id] * 3

    def it_keeps_each_inheritance_level_resolvable_after_renaming(self):
        target = Document()
        target_base = target.styles.add_style("ReportBase", WD_STYLE_TYPE.PARAGRAPH)
        target_base.font.italic = False
        target_notice = target.styles.add_style("Notice", WD_STYLE_TYPE.PARAGRAPH)
        target_notice.base_style = target.styles["ReportBase"]
        target.add_paragraph("old", style="Notice")

        source = Document()
        source_base = source.styles.add_style("ReportBase", WD_STYLE_TYPE.PARAGRAPH)
        source_base.font.italic = True
        source_notice = source.styles.add_style("Notice", WD_STYLE_TYPE.PARAGRAPH)
        source_notice.font.bold = True
        source_notice.base_style = source.styles["ReportBase"]
        source.add_paragraph("new", style="Notice")

        report = target.merge(source)

        notice_id = report.style_id_map["Notice"]
        base_id = report.style_id_map["ReportBase"]
        assert notice_id != "Notice" and base_id != "ReportBase"
        styles_elm = target.styles.element
        # -- every level of the renamed chain is traceable in the merged document --
        assert styles_elm.get_by_id(notice_id).basedOn_val == base_id
        assert _style_by_id(target, base_id).font.italic is True
        # -- the pre-existing chain is untouched --
        assert styles_elm.get_by_id("Notice").basedOn_val == "ReportBase"
        assert target.styles["ReportBase"].font.italic is not True

    def it_reports_affected_paragraphs_when_a_declared_base_style_is_missing(self):
        target = _doc_with_notice(bold=False)
        source = _doc_with_notice(bold=True)
        source.styles["Notice"].element.basedOn_val = "Ghost"

        with pytest.raises(MissingBaseStyleError) as exc_info:
            target.merge(source)

        exc = exc_info.value
        assert exc.style_id == "Notice"
        assert exc.base_style_id == "Ghost"
        assert exc.affected_paragraphs == [(0, "styled with Notice")]
        assert "styled with Notice" in str(exc)

    def it_leaves_the_target_unmodified_when_the_merge_fails(self):
        target = _doc_with_notice(bold=False)
        source = _doc_with_notice(bold=True)
        source.styles["Notice"].element.basedOn_val = "Ghost"
        style_count = len(target.styles)
        paragraph_count = len(target.paragraphs)

        with pytest.raises(MissingBaseStyleError):
            target.merge(source)

        assert len(target.styles) == style_count
        assert len(target.paragraphs) == paragraph_count
        assert target.styles["Notice"].font.bold is not True
        # -- the original target can be retried once the source is fixed --
        source.styles["Notice"].element.basedOn_val = None
        report = target.merge(source)
        assert len(report.imported_style_ids) == 1
        assert target.paragraphs[-1].style.font.bold is True

    def it_remaps_character_styles_used_by_merged_runs(self):
        target = Document()
        target_emph = target.styles.add_style("Emph", WD_STYLE_TYPE.CHARACTER)
        target_emph.font.italic = False
        source = Document()
        source_emph = source.styles.add_style("Emph", WD_STYLE_TYPE.CHARACTER)
        source_emph.font.italic = True
        source.add_paragraph().add_run("emphasized").style = source_emph

        report = target.merge(source)

        (imported_id,) = report.imported_style_ids
        run = target.paragraphs[0].runs[0]
        assert run.style.style_id == imported_id
        assert run.style.font.italic is True
        assert target.styles["Emph"].font.italic is not True

    def it_merges_nothing_from_an_empty_source(self):
        target = _doc_with_notice(bold=False)
        source = Document()

        report = merge_documents(target, source)

        assert report == MergeReport()
        assert len(target.paragraphs) == 1
