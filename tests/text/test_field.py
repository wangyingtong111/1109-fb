"""Tests for field proxies and their cached display results."""

from __future__ import annotations

import io

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


def add_run(paragraph, kind: str, text: str | None = None):
    r = OxmlElement("w:r")
    if kind in ("begin", "separate", "end"):
        fldChar = OxmlElement("w:fldChar")
        fldChar.set(qn("w:fldCharType"), kind)
        r.append(fldChar)
    elif kind == "instruction":
        instrText = OxmlElement("w:instrText")
        instrText.text = text
        r.append(instrText)
    else:
        t = OxmlElement("w:t")
        t.text = text
        r.append(t)
    paragraph._p.append(r)
    return r


def add_simple_field(paragraph, instruction: str, result: str):
    fldSimple = OxmlElement("w:fldSimple")
    fldSimple.set(qn("w:instr"), instruction)
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = result
    r.append(t)
    fldSimple.append(r)
    paragraph._p.append(fldSimple)
    return fldSimple


def add_complex_field(
    paragraph,
    instruction: str | tuple[str, ...],
    result: str | tuple[str, ...],
):
    instructions = (instruction,) if isinstance(instruction, str) else instruction
    results = (result,) if isinstance(result, str) else result
    add_run(paragraph, "begin")
    for fragment in instructions:
        add_run(paragraph, "instruction", fragment)
    add_run(paragraph, "separate")
    for fragment in results:
        add_run(paragraph, "text", fragment)
    add_run(paragraph, "end")


def reload(document):
    stream = io.BytesIO()
    document.save(stream)
    stream.seek(0)
    return Document(stream)


class DescribeField:
    def it_reads_a_simple_field_by_identity(self):
        document = Document()
        paragraph = document.add_paragraph()
        add_simple_field(paragraph, " LABEL ", "Report 7")
        paragraph.add_run("Report 7")

        assert paragraph.text == "Report 7Report 7"
        assert len(paragraph.fields) == 1
        field = paragraph.fields[0]
        assert field.code == " LABEL "
        assert field.result == "Report 7"
        assert field.is_simple

    def it_updates_only_the_selected_simple_field(self):
        document = Document()
        paragraph = document.add_paragraph()
        add_simple_field(paragraph, " LABEL ", "Report 7")
        paragraph.add_run("Report 7")

        paragraph.fields[0].result = "Report 8"

        texts = [t.text for t in paragraph._p.iter(qn("w:t"))]
        assert texts == ["Report 8", "Report 7"]
        assert len(paragraph._p.xpath("./w:fldSimple")) == 1
        assert paragraph.fields[0].code == " LABEL "

    def it_marks_update_requested_without_recalculating(self):
        document = Document()
        paragraph = document.add_paragraph()
        add_simple_field(paragraph, " LABEL ", "Report 7")

        field = paragraph.fields[0]
        field.request_update()

        assert field.dirty
        assert field.result == "Report 7"
        assert field.element.get(qn("w:dirty")) == "true"

        field.result = None
        assert field.dirty
        assert field.result == "Report 7"

    def it_updates_a_complex_field_spanning_several_result_runs(self):
        document = Document()
        paragraph = document.add_paragraph()
        add_complex_field(paragraph, (" REF ", " LABEL "), ("Report ", "7"))
        paragraph.add_run("Report 7")

        field = paragraph.fields[0]
        assert field.code == " REF  LABEL "
        assert field.result == "Report 7"

        field.result = "Report 8"

        assert field.result == "Report 8"
        assert len(paragraph._p.xpath('.//w:fldChar[@w:fldCharType="begin"]')) == 1
        assert len(paragraph._p.xpath('.//w:fldChar[@w:fldCharType="separate"]')) == 1
        assert len(paragraph._p.xpath('.//w:fldChar[@w:fldCharType="end"]')) == 1
        assert paragraph.text == "Report 8Report 7"

    def it_updates_an_outer_field_without_flattening_a_nested_field(self):
        document = Document()
        paragraph = document.add_paragraph()
        add_run(paragraph, "text", "before ")
        add_run(paragraph, "begin")
        add_run(paragraph, "instruction", " OUTER ")
        add_run(paragraph, "separate")
        add_run(paragraph, "text", "old ")
        add_run(paragraph, "begin")
        add_run(paragraph, "instruction", " INNER ")
        add_run(paragraph, "separate")
        add_run(paragraph, "text", "Report 7")
        add_run(paragraph, "end")
        add_run(paragraph, "text", " tail")
        add_run(paragraph, "end")
        add_run(paragraph, "text", " after")

        outer, inner = paragraph.fields
        inner.dirty = True
        outer.result = "Report 8"

        assert outer.result == "Report 8Report 7"
        assert inner.code == " INNER "
        assert inner.result == "Report 7"
        assert inner.dirty
        assert paragraph.text == "before Report 8Report 7 after"

        inner.result = "Inner 8"
        assert inner.result == "Inner 8"

    def it_does_not_swallow_trailing_content_when_the_end_marker_is_missing(self):
        document = Document()
        paragraph = document.add_paragraph()
        add_run(paragraph, "begin")
        add_run(paragraph, "instruction", " OUTER ")
        add_run(paragraph, "separate")
        add_run(paragraph, "text", "cached ")
        paragraph.add_run("ordinary")

        field = paragraph.fields[0]
        assert not field.is_terminated

        field.result = "replacement"

        assert paragraph.text == "cached ordinary"
        assert field.result == "cached ordinary"

    def it_preserves_actual_marker_chains_across_save_and_reload(self):
        document = Document()
        paragraph = document.add_paragraph()
        add_simple_field(paragraph, " LABEL ", "Report 7")
        add_complex_field(paragraph, " REF ", "Report 7")

        paragraph.fields[0].result = "Report 8"
        paragraph.fields[1].result = "Report 8"

        document = reload(document)
        paragraph = document.paragraphs[0]

        assert len(paragraph.fields) == 2
        assert len(paragraph._p.xpath("./w:fldSimple")) == 1
        assert len(paragraph._p.xpath('.//w:fldChar[@w:fldCharType="begin"]')) == 1
        assert len(paragraph._p.xpath('.//w:fldChar[@w:fldCharType="separate"]')) == 1
        assert len(paragraph._p.xpath('.//w:fldChar[@w:fldCharType="end"]')) == 1
        assert paragraph.text == "Report 8Report 8"
