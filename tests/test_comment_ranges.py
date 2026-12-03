# pyright: reportPrivateUsage=false

"""Integration tests for exact character-range comment anchoring."""

from __future__ import annotations

from io import BytesIO

import pytest

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.shared import Pt


class DescribeCommentRanges:
    """Tests for `Document.add_comment_range()`."""

    def it_anchors_only_the_selected_text_in_one_run(self):
        document = Document()
        paragraph = document.add_paragraph()
        run = paragraph.add_run("plan R7 old")
        run.font.size = Pt(12)

        comment = document.add_comment_range(paragraph, 5, 7, "confirmed", "app", "A")

        assert comment.range_text == "R7"
        assert paragraph.text == "plan R7 old"
        assert len([r.text for r in paragraph.runs if r.text]) == 3
        assert [r.font.size for r in paragraph.runs if r.text] == [Pt(12)] * 3

    def it_keeps_the_selection_readable_after_save_and_reload(self):
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run("plan R7 old").bold = True
        comment = document.add_comment_range(paragraph, 5, 7, "confirmed", "app")

        stream = BytesIO()
        document.save(stream)
        stream.seek(0)
        reloaded = Document(stream)

        assert reloaded.comments.get(0) is not None
        assert reloaded.comments.get(0).author == "app"
        assert reloaded.comments.get(0).range_text == "R7"
        assert reloaded.paragraphs[0].text == "plan R7 old"
        assert all(r.bold for r in reloaded.paragraphs[0].runs if r.text)

    def it_preserves_an_overlapping_comment_and_its_distinct_end(self):
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run("plan R7 old")

        old_comment = document.add_comment_range(paragraph, 5, 11, "old", "reviewer")
        new_comment = document.add_comment_range(paragraph, 5, 7, "new", "checker")

        assert old_comment.range_text == "R7 old"
        assert new_comment.range_text == "R7"
        assert paragraph.text == "plan R7 old"

        stream = BytesIO()
        document.save(stream)
        stream.seek(0)
        reloaded = Document(stream)

        assert reloaded.comments.get(0).range_text == "R7 old"
        assert reloaded.comments.get(1).range_text == "R7"
        assert reloaded.comments.get(0).author == "reviewer"
        assert reloaded.comments.get(1).author == "checker"

    def it_does_not_attach_to_adjacent_identical_text(self):
        document = Document()
        first = document.add_paragraph("plan R7 old")
        second = document.add_paragraph("plan R7 old")

        comment = document.add_comment_range(first, 5, 7, "confirmed", "app")

        assert comment.range_text == "R7"
        assert first.text == second.text == "plan R7 old"
        assert second._p.xpath(".//w:commentRangeStart") == []

    def it_can_cross_adjacent_runs_and_preserves_their_styles(self):
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run("plan").bold = True
        paragraph.add_run(" R7 old").italic = True

        comment = document.add_comment_range(paragraph, 3, 7, "confirmed", "app")

        assert comment.range_text == "n R7"
        assert paragraph.text == "plan R7 old"
        assert all(r.bold for r in paragraph.runs if r.text.startswith(("pla", "n")))
        assert all(r.italic for r in paragraph.runs if r.text.startswith((" R7", " old")))

    def it_deduplicates_the_same_coordinate_range(self):
        document = Document()
        paragraph = document.add_paragraph("plan R7 old")

        first = document.add_comment_range(paragraph, 5, 7, "confirmed", "app")
        second = document.add_comment_range(paragraph, 5, 7, "confirmed", "app")

        assert first.comment_id == second.comment_id
        assert len(document.comments) == 1
        assert len(paragraph._p.xpath(".//w:commentRangeStart")) == 1

    @pytest.mark.parametrize(
        ("text", "start", "end", "match"),
        [
            ("ab\ncd", 1, 3, "line break"),
            ("plan R7 old", -1, 2, "negative"),
            ("plan R7 old", 8, 5, "start must be less than end"),
            ("plan R7 old", 0, 20, "outside paragraph text"),
        ],
    )
    def it_reports_invalid_ranges_before_writing_any_marker(
        self, text: str, start: int, end: int, match: str
    ):
        document = Document()
        paragraph = document.add_paragraph(text)

        with pytest.raises(ValueError, match=match):
            document.add_comment_range(paragraph, start, end, "confirmed", "app")

        assert len(document.comments) == 0
        assert paragraph._p.xpath(".//w:commentRangeStart") == []
        assert paragraph.text == text

    def it_reports_an_independent_container_before_writing_any_marker(self):
        document = Document()
        paragraph = document.add_paragraph("label ")
        hyperlink = OxmlElement("w:hyperlink")
        hyperlink.set(
            qn("r:id"),
            document.part.relate_to("https://example.test", RT.HYPERLINK, is_external=True),
        )
        paragraph._p.append(hyperlink)
        r = OxmlElement("w:r")
        t = OxmlElement("w:t")
        t.text = "link"
        r.append(t)
        hyperlink.append(r)

        with pytest.raises(ValueError, match="independent business container"):
            document.add_comment_range(paragraph, 2, 9, "confirmed", "app")

        assert len(document.comments) == 0
        assert paragraph._p.xpath(".//w:commentRangeStart") == []

    def it_reports_a_missing_existing_marker_before_writing_any_new_marker(self):
        document = Document()
        paragraph = document.add_paragraph("plan R7 old")
        document.add_comment_range(paragraph, 5, 7, "existing", "app")
        paragraph._p.remove(paragraph._p.xpath(".//w:commentRangeEnd")[0])

        with pytest.raises(ValueError, match="cannot find w:commentRangeEnd"):
            document.add_comment_range(paragraph, 5, 7, "new", "other")

        assert len(document.comments) == 1
        assert len(paragraph._p.xpath(".//w:commentRangeStart")) == 1
