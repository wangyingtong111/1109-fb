"""Helpers for locating and splitting text ranges in a paragraph.

The WordprocessingML representation of a paragraph has two important coordinate
systems. One is the visible text, where a user selection is expressed as a pair of
character offsets. The other is the XML tree, where a selection must be bounded by
empty run-level marker elements. A selection can fall in the middle of an existing
``w:r`` element, so the run needs to be split before a marker can be placed at that
character boundary.

The helpers in this module keep those coordinate systems separate. They locate a
character range against the actual run elements, split runs without changing their
formatting or their surrounding range markers, and place comment markers at the
resulting run boundaries.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Iterator, NamedTuple

from docx.oxml.ns import qn

if TYPE_CHECKING:
    from docx.oxml.text.paragraph import CT_P
    from docx.oxml.text.run import CT_R
    from docx.oxml.xmlchemy import BaseOxmlElement


class TextSegment(NamedTuple):
    """A contribution to paragraph text and the XML element that contains it."""

    element: BaseOxmlElement
    start: int
    end: int
    kind: str


class RunTextSpan(NamedTuple):
    """The visible-text span occupied by a direct child ``w:r`` element."""

    r: CT_R
    start: int
    end: int


class CommentRangeOffsets(NamedTuple):
    """The start and end character offsets of a comment range in one paragraph."""

    start: int
    end: int


_CHAR_ELEMENT_TAGS = {
    qn("w:br"),
    qn("w:cr"),
    qn("w:noBreakHyphen"),
    qn("w:ptab"),
    qn("w:tab"),
    qn("w:t"),
}


def comment_range_offsets(paragraph: CT_P) -> dict[int, CommentRangeOffsets]:
    """Return comment-id to character-offset mappings for markers in `paragraph`.

    Only marker pairs wholly contained in this paragraph are returned. A range that
    starts in a prior paragraph or ends in a following paragraph is intentionally
    omitted because its offsets cannot be expressed relative to this paragraph alone.
    """
    starts: dict[int, int] = {}
    ends: dict[int, int] = {}
    offset = 0

    for child in paragraph:
        if child.tag == qn("w:commentRangeStart"):
            starts[int(child.get(qn("w:id")))] = offset
        elif child.tag == qn("w:commentRangeEnd"):
            ends[int(child.get(qn("w:id")))] = offset
        else:
            offset += len(_element_text(child))

    return {
        comment_id: CommentRangeOffsets(start, ends[comment_id])
        for comment_id, start in starts.items()
        if comment_id in ends
    }


def comment_marker_ids(paragraph: CT_P) -> set[int]:
    """Return the ids of all range markers appearing directly in `paragraph`."""
    ids: set[int] = set()
    for child in paragraph:
        if child.tag in (qn("w:commentRangeStart"), qn("w:commentRangeEnd")):
            ids.add(int(child.get(qn("w:id"))))
    return ids


def comment_marker_ids_in_document(root: BaseOxmlElement) -> set[int]:
    """Return the ids of all comment range markers in the document tree."""
    ids: set[int] = set()
    for element in root.iter():
        if element.tag in (qn("w:commentRangeStart"), qn("w:commentRangeEnd")):
            ids.add(int(element.get(qn("w:id"))))
    return ids


def insert_comment_boundaries(
    paragraph: CT_P, start: int, end: int, comment_id: int
) -> None:
    """Insert comment start/end markers at character offsets `start` and `end`.

    Runs must already have been split at both offsets. This function deliberately
    inserts empty sibling elements only; it never changes text or run formatting.
    """
    spans = list(_run_text_spans(paragraph))

    first_span = next(
        (span for span in spans if span.start <= start < span.end),
        None,
    )
    last_span = next(
        (span for span in reversed(spans) if span.start < end <= span.end),
        None,
    )
    if first_span is None or last_span is None:
        raise ValueError(
            f"text range ({start}, {end}) does not align with a run boundary"
        )

    first_span.r.insert_comment_range_start_above(comment_id)
    last_span.r.insert_comment_range_end_and_reference_below(comment_id)


def iter_run_text_spans(paragraph: CT_P) -> Iterator[RunTextSpan]:
    """Generate plain-run text spans directly contained in `paragraph`."""
    yield from _run_text_spans(paragraph)


def iter_text_segments(paragraph: CT_P) -> Iterator[TextSegment]:
    """Generate the direct text-bearing children of `paragraph` in document order."""
    offset = 0
    for child in paragraph.inner_content_elements:
        kind = "run" if child.tag == qn("w:r") else "hyperlink"
        text = _element_text(child)
        yield TextSegment(child, offset, offset + len(text), kind)
        offset += len(text)


def split_runs_for_range(paragraph: CT_P, start: int, end: int) -> None:
    """Split direct runs so `start` and `end` fall on run boundaries.

    Only runs whose text intersects the requested range are split. Each split run
    receives a copy of the original run properties, preserving font size, emphasis,
    styles and run attributes.
    """
    split_points: dict[CT_R, set[int]] = {}

    for span in _run_text_spans(paragraph):
        text_len = span.end - span.start
        if text_len == 0:
            continue

        local_points: set[int] = set()
        if span.start < start < span.end:
            local_points.add(start - span.start)
        if span.start < end < span.end:
            local_points.add(end - span.start)
        if local_points:
            split_points[span.r] = local_points

    for r, offsets in split_points.items():
        _replace_run_with_split_parts(r, sorted(offsets))


def validate_comment_markers(root: BaseOxmlElement, ids: set[int]) -> None:
    """Raise `ValueError` when any marker id in `ids` lacks a complete global pair."""
    starts: set[int] = set()
    ends: set[int] = set()

    for element in root.iter():
        if element.tag == qn("w:commentRangeStart"):
            starts.add(int(element.get(qn("w:id"))))
        elif element.tag == qn("w:commentRangeEnd"):
            ends.add(int(element.get(qn("w:id"))))

    for comment_id in ids:
        if comment_id not in starts:
            raise ValueError(
                f"cannot find w:commentRangeStart for existing comment id {comment_id}"
            )
        if comment_id not in ends:
            raise ValueError(
                f"cannot find w:commentRangeEnd for existing comment id {comment_id}"
            )


def comment_range_text(root: BaseOxmlElement, comment_id: int) -> str:
    """Return the document text enclosed by the markers for `comment_id`."""
    active = False
    start_found = False
    end_found = False
    fragments: list[str] = []

    for element in root.iter():
        if element.tag == qn("w:commentRangeStart"):
            if int(element.get(qn("w:id"))) == comment_id:
                if start_found:
                    raise ValueError(
                        f"found more than one w:commentRangeStart for comment id {comment_id}"
                    )
                start_found = active = True
            continue
        if element.tag == qn("w:commentRangeEnd"):
            if int(element.get(qn("w:id"))) == comment_id:
                if not start_found:
                    raise ValueError(
                        "w:commentRangeEnd precedes w:commentRangeStart "
                        f"for comment id {comment_id}"
                    )
                if end_found:
                    raise ValueError(
                        f"found more than one w:commentRangeEnd for comment id {comment_id}"
                    )
                end_found = True
                active = False
            continue
        if active and element.tag in _CHAR_ELEMENT_TAGS:
            fragments.append(str(element))

    if not start_found:
        raise ValueError(f"cannot find w:commentRangeStart for comment id {comment_id}")
    if not end_found:
        raise ValueError(f"cannot find w:commentRangeEnd for comment id {comment_id}")

    return "".join(fragments)


def _element_text(element: BaseOxmlElement) -> str:
    """Return the visible-text equivalent of a run or hyperlink element."""
    return "".join(str(child) for child in element.iter() if child.tag in _CHAR_ELEMENT_TAGS)


def _run_text_spans(paragraph: CT_P) -> Iterator[RunTextSpan]:
    offset = 0
    for child in paragraph:
        if child.tag == qn("w:r"):
            text_len = len(_element_text(child))
            yield RunTextSpan(child, offset, offset + text_len)
            offset += text_len
        elif child.tag == qn("w:hyperlink"):
            offset += len(_element_text(child))


def _replace_run_with_split_parts(r: CT_R, offsets: list[int]) -> None:
    """Replace `r` with len(offsets)+1 adjacent runs split at local character offsets."""
    parts = _split_run(r, offsets)
    parent = r.getparent()
    idx = parent.index(r)
    parent.remove(r)
    for offset, part in enumerate(parts):
        parent.insert(idx + offset, part)


def _split_run(r: CT_R, offsets: list[int]) -> list[CT_R]:
    """Return adjacent copies of `r` partitioned at local character `offsets`."""
    boundaries = [0, *offsets, len(_element_text(r))]
    pieces: list[CT_R] = []

    for _ in boundaries[:-1]:
        piece = copy.deepcopy(r)
        piece.clear_content()
        pieces.append(piece)

    piece_idx = 0
    cursor = 0
    next_boundary_idx = 1

    for child in list(r):
        if child.tag == qn("w:rPr"):
            continue

        child_text = str(child) if child.tag in _CHAR_ELEMENT_TAGS else ""
        child_len = len(child_text)

        if child_len == 0:
            pieces[piece_idx].append(copy.deepcopy(child))
            continue

        if child.tag == qn("w:t"):
            text = child.text or ""
            child_cursor = 0
            while child_cursor < child_len:
                if (
                    cursor == boundaries[next_boundary_idx]
                    and next_boundary_idx < len(boundaries) - 1
                ):
                    next_boundary_idx += 1
                    piece_idx += 1
                boundary = boundaries[next_boundary_idx]
                take = min(boundary - cursor, child_len - child_cursor)
                chunk = text[child_cursor : child_cursor + take]
                _append_text_chunk(pieces[piece_idx], child, chunk)
                child_cursor += take
                cursor += take

                if cursor == boundary and next_boundary_idx < len(boundaries) - 1:
                    next_boundary_idx += 1
                    piece_idx += 1
            continue

        pieces[piece_idx].append(copy.deepcopy(child))
        cursor += child_len
        if cursor == boundaries[next_boundary_idx] and next_boundary_idx < len(boundaries) - 1:
            next_boundary_idx += 1
            piece_idx += 1

    return pieces


def _append_text_chunk(piece: CT_R, source_t: BaseOxmlElement, text: str) -> None:
    """Append a `w:t` element containing `text`, preserving source attributes."""
    t = copy.deepcopy(source_t)
    t.text = text
    if text != text.strip():
        t.set(qn("xml:space"), "preserve")
    piece.append(t)
