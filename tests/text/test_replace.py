"""Test suite for run-aware placeholder replacement (``docx.text.replacement``).

These tests exercise the acceptance scenario from the approved-template case:
a placeholder split across runs beside a bold fixed word and an italic suffix,
round-trip serialization, independent hyperlink boundaries, explicit skip policy
and atomic batch validation.
"""

from __future__ import annotations

from io import BytesIO

import pytest

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.replacement import (
    PlaceholderBoundaryError,
    PlaceholderNotFoundError,
    ReplacementBoundaryPolicy,
)


def _reopen(document: Document) -> Document:
    buffer = BytesIO()
    document.save(buffer)
    buffer.seek(0)
    return Document(buffer)


def _canonical_document(styled: bool = True):
    """Build the critical-docx-01 paragraph: bold ``fixed``, split ``{ref}``,
    italic ``end``."""
    document = Document()
    paragraph = document.add_paragraph()
    paragraph.add_run("fixed").bold = styled
    paragraph.add_run("{re")
    paragraph.add_run("f}")
    paragraph.add_run("end").italic = styled
    return document, paragraph


def _add_external_hyperlink(paragraph, text: str, url: str):
    """Append a ``w:hyperlink`` with one run carrying `text` and an external rel."""
    hyperlink = OxmlElement("w:hyperlink")
    r_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    hyperlink.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    text_node = OxmlElement("w:t")
    text_node.text = text
    run.append(text_node)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)
    return hyperlink, r_id


class DescribeFragmentReplacement:
    """Behavior of ``Paragraph.replace_*`` and ``Document.replace_placeholders``."""

    def it_replaces_the_split_critical_case_and_keeps_styles_after_reload(self):
        document, paragraph = _canonical_document(styled=True)

        assert paragraph.replace_placeholder("{ref}", "R7") == 1

        assert paragraph.text == "fixedR7end"
        assert [run.text for run in paragraph.runs] == ["fixed", "R7", "end"]
        assert paragraph.runs[0].bold is True
        assert paragraph.runs[-1].italic is True
        # The replacement inherits the placeholder fragment's own (unstyled) rPr.
        assert paragraph.runs[1].bold is None
        assert paragraph.runs[1].italic is None

        reloaded = _reopen(document).paragraphs[0]
        assert reloaded.text == "fixedR7end"
        assert [run.text for run in reloaded.runs] == ["fixed", "R7", "end"]
        assert reloaded.runs[0].bold is True
        assert reloaded.runs[-1].italic is True
        assert reloaded.runs[1].text == "R7"

    def it_replaces_the_plain_case_without_direct_formatting(self):
        document, paragraph = _canonical_document(styled=False)

        paragraph.replace_text("{ref}", "R7")

        assert paragraph.text == "fixedR7end"
        assert _reopen(document).paragraphs[0].text == "fixedR7end"

    def it_keeps_adjacent_underline_and_the_field_fragments_style(self):
        document = Document()
        paragraph = document.add_paragraph()
        title = paragraph.add_run("Notice")
        title.bold = True
        title.underline = True
        first_fragment = paragraph.add_run("{re")
        first_fragment.underline = True
        paragraph.add_run("f}")
        suffix = paragraph.add_run("end")
        suffix.italic = True

        paragraph.replace_placeholders({"{ref}": "R7"})

        assert paragraph.text == "NoticeR7end"
        runs = paragraph.runs
        assert runs[0].text == "Notice"
        assert runs[0].bold is True
        assert runs[0].underline is True
        assert runs[1].text == "R7"
        assert runs[1].underline is True
        assert runs[-1].text == "end"
        assert runs[-1].italic is True

        reloaded = _reopen(document).paragraphs[0]
        assert reloaded.text == "NoticeR7end"
        assert reloaded.runs[0].bold is True
        assert reloaded.runs[0].underline is True
        assert reloaded.runs[1].underline is True
        assert reloaded.runs[-1].italic is True

    def it_preserves_the_direct_text_full_overwrite_contract(self):
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run("a").bold = True
        paragraph.add_run("b").italic = True

        paragraph.text = "rebuilt"

        assert paragraph.text == "rebuilt"
        assert len(paragraph.runs) == 1
        assert paragraph.runs[0].bold is None
        assert paragraph.runs[0].italic is None

        run = paragraph.add_run("x")
        run.bold = True
        run.text = "y"
        assert run.text == "y"
        assert run.bold is True

    def it_replaces_every_occurrence_and_can_limit_count(self):
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run("{re")
        paragraph.add_run("f}")
        paragraph.add_run(" and ")
        paragraph.add_run("{re")
        paragraph.add_run("f}")
        assert paragraph.text == "{ref} and {ref}"

        assert paragraph.replace_placeholder("{ref}", "R7") == 2
        assert paragraph.text == "R7 and R7"

        limited_document = Document()
        limited = limited_document.add_paragraph()
        limited.add_run("{re")
        limited.add_run("f}")
        limited.add_run(" middle ")
        limited.add_run("{re")
        limited.add_run("f}")

        assert limited.replace_text("{ref}", "R7", count=1) == 1
        assert limited.text == "R7 middle {ref}"

    def it_replaces_a_placeholder_split_inside_one_hyperlink_and_keeps_relation(self):
        document = Document()
        paragraph = document.add_paragraph()
        hyperlink, r_id = _add_external_hyperlink(paragraph, "{re", "https://inside.test/")
        second_run = OxmlElement("w:r")
        second_text = OxmlElement("w:t")
        second_text.text = "f}"
        second_run.append(second_text)
        hyperlink.append(second_run)
        paragraph.add_run(" tail")

        assert paragraph.text == "{ref} tail"
        assert paragraph.replace_placeholder("{ref}", "R7") == 1

        assert paragraph.text == "R7 tail"
        assert len(paragraph.hyperlinks) == 1
        link = paragraph.hyperlinks[0]
        assert link._hyperlink.rId == r_id
        assert link.address == "https://inside.test/"
        assert [run.text for run in link.runs] == ["R7"]

        reloaded = _reopen(document).paragraphs[0]
        assert reloaded.text == "R7 tail"
        assert len(reloaded.hyperlinks) == 1
        assert reloaded.hyperlinks[0].address == "https://inside.test/"
        assert reloaded.hyperlinks[0].runs[0].text == "R7"

    def it_rejects_a_placeholder_spanning_two_independent_hyperlinks(self):
        document = Document()
        paragraph = document.add_paragraph()
        _h1, r_id_1 = _add_external_hyperlink(paragraph, "{re", "https://a.test/")
        _h2, r_id_2 = _add_external_hyperlink(paragraph, "f}", "https://b.test/")

        assert paragraph.text == "{ref}"
        with pytest.raises(PlaceholderBoundaryError) as exc_info:
            paragraph.replace_placeholder("{ref}", "R7")

        error = exc_info.value
        assert error.placeholder == "{ref}"
        assert len(error.boundaries) == 2
        message = str(error)
        assert "a.test" in message
        assert "b.test" in message

        # The failed call changed nothing in memory ...
        assert paragraph.text == "{ref}"
        assert [link._hyperlink.rId for link in paragraph.hyperlinks] == [r_id_1, r_id_2]
        assert [link.address for link in paragraph.hyperlinks] == [
            "https://a.test/",
            "https://b.test/",
        ]

        # ... and the serialized/re-read document still carries both relations.
        reloaded = _reopen(document).paragraphs[0]
        assert reloaded.text == "{ref}"
        assert [link.address for link in reloaded.hyperlinks] == [
            "https://a.test/",
            "https://b.test/",
        ]

    def it_skips_cross_hyperlink_occurrences_under_explicit_policy(self):
        document = Document()
        paragraph = document.add_paragraph()
        _add_external_hyperlink(paragraph, "{re", "https://a.test/")
        _add_external_hyperlink(paragraph, "f}", "https://b.test/")

        assert paragraph.replace_placeholder("{ref}", "R7", boundary="skip") == 0
        assert paragraph.text == "{ref}"
        assert [link.address for link in paragraph.hyperlinks] == [
            "https://a.test/",
            "https://b.test/",
        ]

        with pytest.raises(PlaceholderBoundaryError):
            paragraph.replace_placeholder(
                "{ref}", "R7", boundary=ReplacementBoundaryPolicy.RAISE
            )

    def it_rejects_a_match_spanning_a_direct_run_and_a_hyperlink(self):
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run("{re")
        _add_external_hyperlink(paragraph, "f}", "https://mixed.test/")

        assert paragraph.text == "{ref}"
        with pytest.raises(PlaceholderBoundaryError):
            paragraph.replace_placeholder("{ref}", "R7")
        assert paragraph.text == "{ref}"
        assert paragraph.hyperlinks[0].address == "https://mixed.test/"

    def it_is_atomic_for_a_batch_when_the_second_variable_fails(self):
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run("fixed").bold = True
        paragraph.add_run("{re")
        paragraph.add_run("f}")
        _add_external_hyperlink(paragraph, "{cas", "https://a.test/")
        _add_external_hyperlink(paragraph, "e}", "https://b.test/")
        paragraph.add_run("end").italic = True

        original_text = "fixed{ref}{case}end"
        assert paragraph.text == original_text

        with pytest.raises(PlaceholderBoundaryError):
            paragraph.replace_placeholders({"{ref}": "R7", "{case}": "C9"})

        # Neither variable was committed and the neighboring styles survive.
        assert paragraph.text == original_text
        assert "R7" not in paragraph.text
        assert "C9" not in paragraph.text
        assert paragraph.runs[0].bold is True
        assert paragraph.runs[-1].italic is True
        assert [link.address for link in paragraph.hyperlinks] == [
            "https://a.test/",
            "https://b.test/",
        ]

        reloaded = _reopen(document).paragraphs[0]
        assert reloaded.text == original_text
        assert reloaded.runs[0].bold is True
        assert reloaded.runs[-1].italic is True
        assert [link.address for link in reloaded.hyperlinks] == [
            "https://a.test/",
            "https://b.test/",
        ]

    def it_applies_a_successful_batch_of_two_consecutive_variables(self):
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run("编号 ").bold = True
        paragraph.add_run("{re")
        paragraph.add_run("f}")
        paragraph.add_run(" 案号 ")
        paragraph.add_run("{ca")
        paragraph.add_run("se}")
        paragraph.add_run(" 完").italic = True

        result = paragraph.replace_placeholders({"{ref}": "R7", "{case}": "C9"})

        assert result == {"{ref}": 1, "{case}": 1}
        assert paragraph.text == "编号 R7 案号 C9 完"
        assert paragraph.runs[0].bold is True
        assert paragraph.runs[-1].italic is True

        reloaded = _reopen(document).paragraphs[0]
        assert reloaded.text == "编号 R7 案号 C9 完"
        assert reloaded.runs[0].bold is True
        assert reloaded.runs[-1].italic is True

    def it_is_atomic_across_paragraphs_for_the_document_batch(self):
        document = Document()
        first = document.add_paragraph()
        first.add_run("{re")
        first.add_run("f}")
        second = document.add_paragraph()
        _add_external_hyperlink(second, "{cas", "https://a.test/")
        _add_external_hyperlink(second, "e}", "https://b.test/")

        with pytest.raises(PlaceholderBoundaryError):
            document.replace_placeholders({"{ref}": "R7", "{case}": "C9"})

        assert first.text == "{ref}"
        assert second.text == "{case}"
        assert [link.address for link in second.hyperlinks] == [
            "https://a.test/",
            "https://b.test/",
        ]

        reloaded = _reopen(document)
        assert reloaded.paragraphs[0].text == "{ref}"
        assert reloaded.paragraphs[1].text == "{case}"
        assert [link.address for link in reloaded.paragraphs[1].hyperlinks] == [
            "https://a.test/",
            "https://b.test/",
        ]

    def it_reports_missing_placeholders_only_when_strict(self):
        document = Document()
        paragraph = document.add_paragraph("nothing here")

        assert paragraph.replace_placeholders({"missing": "X"}) == {"missing": 0}
        assert paragraph.text == "nothing here"

        with pytest.raises(PlaceholderNotFoundError):
            paragraph.replace_placeholders({"missing": "X"}, strict=True)
        assert paragraph.text == "nothing here"

        with pytest.raises(PlaceholderNotFoundError):
            document.replace_placeholders({"nope": "Y"}, strict=True)

    def it_validates_arguments(self):
        paragraph = Document().add_paragraph("x")
        with pytest.raises(ValueError):
            paragraph.replace_text("", "Y")
        with pytest.raises(TypeError):
            paragraph.replace_placeholder("{x}", 1)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            paragraph.replace_text("{x}", "Y", boundary="merge")
