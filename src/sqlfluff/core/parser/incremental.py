"""Statement-aware incremental parsing with reuse of unchanged statements.

The :class:`IncrementalParser` is a stateful helper for tools which maintain
a long SQL file through many small edits (for example an editor or a batch
SQL maintenance job). After the first full parse, every subsequent update
only re-parses the smallest range of *real statements* touched by the edit.
Unchanged statement trees are reused from the previous confirmed parse and
rebased onto the new input, so their position markers -- and therefore any
downstream consumer -- report the correct offsets in the current text.

Statement boundaries are taken from the dialect's own lexer and parser:
``statement`` segments mark real statements and ``statement_terminator``
segments mark real separators. A semicolon inside a string literal or a
comment is tokenised as part of that literal/comment and is therefore never
treated as a separator, and callers never have to re-implement SQL syntax
detection themselves.

The session only targets literal, non-templated SQL files (the normal
editor/batch-maintenance case). All of the existing parse entry points
(:func:`sqlfluff.parse`, :meth:`sqlfluff.core.Linter.parse_string`,
:meth:`Parser.parse`, ...) are untouched.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Any, Optional, Sequence, cast

from sqlfluff.core.config import FluffConfig
from sqlfluff.core.errors import SQLBaseError, SQLParseError
from sqlfluff.core.parser.helpers import check_still_complete
from sqlfluff.core.parser.lexer import PyLexer
from sqlfluff.core.parser.markers import PositionMarker
from sqlfluff.core.parser.parser import Parser
from sqlfluff.core.parser.segments import BaseFileSegment, BaseSegment, EndOfFile
from sqlfluff.core.templaters import TemplatedFile

__all__ = (
    "Edit",
    "StatementPosition",
    "IncrementalStatement",
    "IncrementalParseResult",
    "IncrementalParser",
    "IncrementalParseSession",
)


@dataclass(frozen=True)
class Edit:
    """A single edit expressed against the previous confirmed text.

    Args:
        start: Character offset of the start of the replaced range in the
            previous text.
        end: Character offset of the end of the replaced range in the
            previous text. Use ``start == end`` for a pure insertion.
        replacement: The text inserted in place of ``old[start:end]``. Use
            an empty string for a pure deletion.
    """

    start: int
    end: int
    replacement: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.start, int) or not isinstance(self.end, int):
            raise TypeError("Edit offsets must be integers.")
        if self.start < 0 or self.end < self.start:
            raise ValueError(
                f"Invalid edit range [{self.start}, {self.end}); "
                "expected 0 <= start <= end."
            )

    @property
    def length_delta(self) -> int:
        """The change in text length caused by this edit."""
        return len(self.replacement) - (self.end - self.start)


@dataclass(frozen=True)
class StatementPosition:
    """The position of a statement in the current source text."""

    start_offset: int
    end_offset: int
    line_no: int
    line_pos: int

    @property
    def start(self) -> tuple[int, int]:
        """``(line_no, line_pos)`` using 1-based line and column."""
        return self.line_no, self.line_pos

    def as_dict(self) -> dict[str, int]:
        """Serialise the position to a plain dictionary."""
        return {
            "start_offset": self.start_offset,
            "end_offset": self.end_offset,
            "line_no": self.line_no,
            "line_pos": self.line_pos,
        }


class _OffsetMap:
    """Map character offsets between two versions of the same text.

    Built from :func:`difflib.SequenceMatcher` opcodes. Equal regions keep
    their offsets; each non-equal opcode contributes a length delta. Range
    boundaries are mapped with side awareness so an insertion exactly at a
    boundary (including end-of-file) is included by the right-hand end.
    """

    def __init__(self, old_text: str, new_text: str) -> None:
        matcher = difflib.SequenceMatcher(None, old_text, new_text, autojunk=False)
        self._opcodes = matcher.get_opcodes()
        self._changes: list[tuple[int, int, int, int]] = [
            (i1, i2, j1, j2)
            for tag, i1, i2, j1, j2 in self._opcodes
            if tag != "equal"
        ]

    def old_to_new(self, pos: int, *, right: bool = False) -> int:
        """Map an offset in the old text to an offset in the new text.

        For a pure insertion at ``pos`` (zero-length old interval), ``right``
        selects the offset just after the inserted text rather than the
        offset just before it. This is used for the end boundary of a
        reparse range so that a range ending on an end-of-file point includes
        all of the new content.
        """
        mapped = pos
        for old_start, old_end, new_start, new_end in self._changes:
            delta = (new_end - new_start) - (old_end - old_start)
            if pos < old_start:
                # The change lies after the boundary; it cannot shift it.
                continue
            if pos > old_end:
                # The boundary is after this change; accumulate its shift.
                mapped += delta
                continue
            # The boundary falls inside (or exactly on an edge of) a changed
            # interval. Map to the appropriate edge of the new interval.
            if old_start == old_end:
                return new_end if right else new_start
            return new_end if right else new_start
        return mapped

    def changed_old_intervals(self) -> list[tuple[int, int]]:
        """Return the non-equal intervals in old coordinates."""
        return [
            (i1, i2)
            for i1, i2, _j1, _j2 in self._changes
        ]


def _shift_position_marker(
    marker: PositionMarker, new_templated_file: TemplatedFile, delta: int
) -> PositionMarker:
    """Return a marker shifted by ``delta`` characters onto a new file."""
    return PositionMarker(
        source_slice=slice(
            marker.source_slice.start + delta,
            marker.source_slice.stop + delta,
        ),
        templated_slice=slice(
            marker.templated_slice.start + delta,
            marker.templated_slice.stop + delta,
        ),
        templated_file=new_templated_file,
        # Reset working coordinates so they are recomputed from the new file.
        working_line_no=-1,
        working_line_pos=-1,
    )


def rebase_tree(
    segment: BaseSegment, new_templated_file: TemplatedFile, delta: int
) -> BaseSegment:
    """Deep-copy ``segment`` and shift every position marker by ``delta``.

    Segment trees are immutable, so a reused subtree is copied before its
    markers are rewritten. The copy keeps the original segment identities
    (``uuid`` values), which keeps identity continuity for reused statements.
    """
    copied = segment.copy()

    def _rebase(node: BaseSegment) -> None:
        marker = node.pos_marker
        if marker is not None:
            node.pos_marker = _shift_position_marker(
                marker, new_templated_file, delta
            )
        for child in node.segments:
            _rebase(child)

    _rebase(copied)
    return copied


def _segment_span(segment: BaseSegment) -> tuple[int, int]:
    """Return the ``(start, stop)`` source offsets of a segment."""
    marker = segment.pos_marker
    if marker is None:
        return 0, 0
    return marker.source_slice.start, marker.source_slice.stop


def _intervals_overlap(
    a_start: int, a_end: int, b_start: int, b_end: int
) -> bool:
    """Return whether two half-open intervals overlap.

    Point edits (``a_start == a_end``) count when the point falls inside or
    exactly on the boundary of the other interval.
    """
    if a_start == a_end:
        return b_start <= a_start <= b_end
    if b_start == b_end:
        return a_start <= b_start <= a_end
    return max(a_start, b_start) < min(a_end, b_end)


class IncrementalStatement:
    """A single logical statement in a confirmed incremental parse.

    Instances are owned by an :class:`IncrementalParseResult`. The same
    logical statement keeps the same :attr:`statement_id` across consecutive
    updates whenever it is reused or aligned with the previous round.

    The :attr:`segment` is a real ``StatementSegment`` inside the result's
    root tree, and its position marker already refers to the current input,
    so downstream code (rules, position reporting, ...) works unchanged.
    """

    def __init__(
        self,
        *,
        statement_id: int,
        index: int,
        segment: BaseSegment,
        group_start: int,
        group_end: int,
        origin: str,
        comments: Sequence[BaseSegment] = (),
    ) -> None:
        self.statement_id = statement_id
        self.index = index
        self.segment = segment
        self.group_start = group_start
        self.group_end = group_end
        self.origin = origin
        self.comments: tuple[BaseSegment, ...] = tuple(comments)

    @property
    def id(self) -> int:
        """Stable identity of this statement across edits."""
        return self.statement_id

    @property
    def raw(self) -> str:
        """The statement source text (without surrounding trivia/separator)."""
        return self.segment.raw

    @property
    def pos_marker(self) -> Optional[PositionMarker]:
        """The rebased position marker of the statement in the current text."""
        return self.segment.pos_marker

    @property
    def start_offset(self) -> int:
        """Character offset of the statement start in the current text."""
        marker = self.segment.pos_marker
        assert marker is not None
        return marker.source_slice.start

    @property
    def end_offset(self) -> int:
        """Character offset of the statement end in the current text."""
        marker = self.segment.pos_marker
        assert marker is not None
        return marker.source_slice.stop

    @property
    def line_no(self) -> int:
        """1-based line number of the statement start."""
        assert self.segment.pos_marker is not None
        return self.segment.pos_marker.line_no

    @property
    def line_pos(self) -> int:
        """1-based column of the statement start."""
        assert self.segment.pos_marker is not None
        return self.segment.pos_marker.line_pos

    @property
    def changed(self) -> bool:
        """Whether this statement was re-parsed in the latest update."""
        return self.origin != "reused"

    def position(self) -> StatementPosition:
        """Return the current position of the statement in the input."""
        return StatementPosition(
            start_offset=self.start_offset,
            end_offset=self.end_offset,
            line_no=self.line_no,
            line_pos=self.line_pos,
        )

    def get_position(self) -> StatementPosition:
        """Alias for :meth:`position` for callers preferring a method."""
        return self.position()

    def __repr__(self) -> str:
        return (
            f"<IncrementalStatement id={self.statement_id} "
            f"index={self.index} pos={self.start_offset} "
            f"origin={self.origin!r} raw={self.raw[:30]!r}>"
        )


class IncrementalParseResult:
    """The confirmed result of one parse or incremental update."""

    def __init__(
        self,
        *,
        text: str,
        dialect: str,
        root: BaseSegment,
        statements: Sequence[IncrementalStatement],
        violations: Sequence[SQLBaseError],
        round_number: int,
        reused_count: int = 0,
        reparsed_count: int = 0,
    ) -> None:
        self.text = text
        self.dialect = dialect
        self.root = root
        self.statements: tuple[IncrementalStatement, ...] = tuple(statements)
        self.violations: tuple[SQLBaseError, ...] = tuple(violations)
        self.round = round_number
        self.reused_count = reused_count
        self.reparsed_count = reparsed_count
        self._by_id: dict[int, IncrementalStatement] = {
            statement.statement_id: statement for statement in self.statements
        }

    @property
    def statement_count(self) -> int:
        """Number of logical statements in the file."""
        return len(self.statements)

    def statement_by_id(self, statement_id: int) -> IncrementalStatement:
        """Return the statement with the given stable identity.

        Raises:
            KeyError: If no statement currently carries that identity (for
                example because an edit removed it).
        """
        return self._by_id[statement_id]

    def get_statement(self, statement_id: int) -> Optional[IncrementalStatement]:
        """Return the statement with the given identity, or ``None``."""
        return self._by_id.get(statement_id)

    def positions(self) -> list[StatementPosition]:
        """Return the current positions of all statements in document order."""
        return [statement.position() for statement in self.statements]

    def as_record(self, show_raw: bool = True) -> dict[str, Any]:
        """Serialise the assembled root tree like the regular parse API."""
        record = self.root.as_record(show_raw=show_raw)
        assert record is not None
        return record

    def __repr__(self) -> str:
        return (
            f"<IncrementalParseResult round={self.round} "
            f"statements={self.statement_count} "
            f"reused={self.reused_count} reparsed={self.reparsed_count}>"
        )


@dataclass
class _Group:
    """A contiguous slice of the file rooted at one real statement.

    Groups partition the direct children of the file root. A group starts
    just after the previous real terminator (or at file start) and contains
    the leading trivia (comments/whitespace/newlines), the statement and
    its terminator. Trivia after a terminator therefore belongs to the
    following statement's group, preserving the original relative
    attribution of comments and statements. A final group without a
    statement holds trailing trivia and the end-of-file marker.
    """

    index: int
    items: list[BaseSegment]
    start: int
    end: int
    statement: Optional[BaseSegment] = None
    terminator: Optional[BaseSegment] = None


def _build_groups(root: BaseSegment) -> list[_Group]:
    """Partition a parsed file root's direct children into statement groups."""
    groups: list[_Group] = []
    current_items: list[BaseSegment] = []
    current_statement: Optional[BaseSegment] = None

    def _flush() -> None:
        nonlocal current_items, current_statement
        if not current_items:
            return
        starts = [_segment_span(item)[0] for item in current_items]
        ends = [_segment_span(item)[1] for item in current_items]
        terminator = next(
            (item for item in current_items if item.is_type("statement_terminator")),
            None,
        )
        groups.append(
            _Group(
                index=len(groups),
                items=current_items,
                start=min(starts),
                end=max(ends),
                statement=current_statement,
                terminator=terminator,
            )
        )
        current_items = []
        current_statement = None

    for child in root.segments:
        current_items.append(child)
        if child.is_type("statement") and current_statement is None:
            current_statement = child
        # A real terminator closes the group which owns the preceding
        # statement. The next child begins the next group (its leading trivia).
        if child.is_type("statement_terminator"):
            _flush()
    _flush()
    return groups


def _outermost_statements(root: BaseSegment) -> list[BaseSegment]:
    """Return the logical statements in document order.

    These are the outermost segments carrying the ``statement`` type. In the
    ANSI dialect they are direct children of the file root; dialects which wrap
    statements (for example T-SQL batches) still yield their statements here,
    while nested ``StatementSegment`` references inside another statement are
    excluded.
    """
    result: list[BaseSegment] = []

    def _walk(segment: BaseSegment, inside_statement: bool) -> None:
        is_statement = segment.is_type("statement")
        if is_statement and not inside_statement:
            result.append(segment)
            inside_statement = True
        for child in segment.segments:
            _walk(child, inside_statement)

    _walk(root, False)
    return result


def _comments_before_statement(statement: BaseSegment) -> tuple[BaseSegment, ...]:
    """Return the comment segments in the leading trivia run of a statement.

    The run walks backwards through the statement's siblings until a code
    segment (typically the previous terminator) is reached, so a comment keeps
    its original relative attribution to the following statement.
    """
    parent_info = statement.get_parent()
    if parent_info is None:
        return ()
    parent, index = parent_info
    comments: list[BaseSegment] = []
    for sibling in reversed(parent.segments[:index]):
        if sibling.is_type("comment"):
            comments.append(sibling)
        elif sibling.is_code:
            break
        # Whitespace, newlines and meta segments are skipped.
    comments.reverse()
    return tuple(comments)


class IncrementalParser:
    """Stateful incremental parser reusing unchanged statement trees.

    Typical usage::

        session = IncrementalParser(dialect="ansi")
        first = session.parse(original_sql)
        # ... the file is edited to ``updated_sql`` ...
        updated = session.update(updated_sql)

    The returned :class:`IncrementalParseResult` exposes the current
    statements with stable identities and positions in the new text, plus a
    fully assembled root tree whose reused statements carry rebased position
    markers. Consecutive calls to :meth:`update` build on the last confirmed
    result.
    """

    def __init__(
        self,
        dialect: Optional[str] = None,
        config: Optional[FluffConfig] = None,
        *,
        fname: str = "<string>",
    ) -> None:
        if config is not None and dialect is not None:
            raise ValueError(
                "IncrementalParser does not support setting both `config` "
                "and `dialect`."
            )
        self.config = config or FluffConfig.from_kwargs(
            dialect=dialect or "ansi"
        )
        self.dialect: str = self.config.get("dialect") or "ansi"
        self.fname = fname
        self._lexer = PyLexer(config=self.config)
        self._parser = Parser(config=self.config)
        self._root_cls: type[BaseFileSegment] = (
            self.config.get("dialect_obj").get_root_segment()
        )
        self._result: Optional[IncrementalParseResult] = None
        self._id_counter = 0
        self._round = 0

    @property
    def result(self) -> Optional[IncrementalParseResult]:
        """The last confirmed parse result, or ``None`` before :meth:`parse`."""
        return self._result

    @property
    def statements(self) -> tuple[IncrementalStatement, ...]:
        """Statements of the last confirmed result."""
        if self._result is None:
            return ()
        return self._result.statements

    def _next_statement_id(self) -> int:
        self._id_counter += 1
        return self._id_counter

    def _lex_text(
        self, text: str
    ) -> tuple[TemplatedFile, tuple[BaseSegment, ...], list[SQLBaseError]]:
        templated_file = TemplatedFile.from_string(text)
        segments, lex_errors = self._lexer.lex(templated_file)
        violations: list[SQLBaseError] = []
        violations.extend(lex_errors)
        return templated_file, tuple(segments), violations

    def _parse_tokens(
        self, segments: tuple[BaseSegment, ...]
    ) -> tuple[Optional[BaseSegment], list[SQLBaseError]]:
        try:
            root = self._parser.parse(segments, fname=self.fname)
        except SQLParseError as err:
            return None, [err]
        if root is None:
            return None, []
        return root, []

    def parse(self, sql: str) -> IncrementalParseResult:
        """Parse ``sql`` in full and establish the reuse baseline."""
        self._round = 1
        result = self._parse_full_result(sql, round_number=1)
        self._result = result
        return result

    def _parse_full_result(
        self,
        text: str,
        *,
        round_number: int,
        previous: Optional[IncrementalParseResult] = None,
    ) -> IncrementalParseResult:
        _tf, segments, lex_violations = self._lex_text(text)
        root, parse_violations = self._parse_tokens(segments)
        violations = list(lex_violations) + list(parse_violations)
        if root is None:
            # Extremely defensive: a normal dialect file always yields a root.
            raise SQLParseError(
                "Incremental parser failed to parse the file.", segment=None
            )
        return self._make_result(
            text=text,
            root=root,
            violations=violations,
            round_number=round_number,
            previous=previous,
        )

    def _make_result(
        self,
        *,
        text: str,
        root: BaseSegment,
        violations: Sequence[SQLBaseError],
        round_number: int,
        previous: Optional[IncrementalParseResult],
        extra_violations: Sequence[SQLBaseError] = (),
    ) -> IncrementalParseResult:
        """Build a result record from an assembled (or freshly parsed) root."""
        statement_segments = _outermost_statements(root)
        if previous is None:
            ids = [self._next_statement_id() for _ in statement_segments]
            origins = ["initial"] * len(statement_segments)
        else:
            ids = self._align_statement_ids_global(statement_segments, previous)
            previous_uuids = {
                statement.segment.uuid for statement in previous.statements
            }
            origins = [
                "reused" if segment.uuid in previous_uuids else "reparsed"
                for segment in statement_segments
            ]

        statements: list[IncrementalStatement] = []
        for index, (segment, statement_id, origin) in enumerate(
            zip(statement_segments, ids, origins)
        ):
            start, end = _segment_span(segment)
            statements.append(
                IncrementalStatement(
                    statement_id=statement_id,
                    index=index,
                    segment=segment,
                    group_start=start,
                    group_end=end,
                    origin=origin,
                    comments=_comments_before_statement(segment),
                )
            )
        reused_count = sum(1 for origin in origins if origin == "reused")
        reparsed_count = sum(1 for origin in origins if origin != "reused")
        all_violations = list(violations) + list(extra_violations)
        return IncrementalParseResult(
            text=text,
            dialect=self.dialect,
            root=root,
            statements=statements,
            violations=all_violations,
            round_number=round_number,
            reused_count=reused_count,
            reparsed_count=reparsed_count,
        )

    def _align_statement_ids_global(
        self,
        new_segments: Sequence[BaseSegment],
        previous: IncrementalParseResult,
    ) -> list[int]:
        """Assign stable ids to the new statement sequence.

        Reused statement trees keep their ``uuid`` (rebasing copies preserve
        it), so identity is recovered by uuid first. Remaining freshly parsed
        statements are aligned against the previous sequence by raw text via
        a diff, which keeps the same identity for an edited statement in the
        same slot and mints ids only for genuinely new statements.
        """
        previous_by_uuid = {
            statement.segment.uuid: statement.statement_id
            for statement in previous.statements
        }
        ids: list[Optional[int]] = [None] * len(new_segments)
        consumed_old_ids: set[int] = set()
        for index, segment in enumerate(new_segments):
            old_id = previous_by_uuid.get(segment.uuid)
            if old_id is not None:
                ids[index] = old_id
                consumed_old_ids.add(old_id)

        unmatched_new = [
            index for index, statement_id in enumerate(ids) if statement_id is None
        ]
        unmatched_old = [
            statement
            for statement in previous.statements
            if statement.statement_id not in consumed_old_ids
        ]
        if unmatched_new and unmatched_old:
            new_raws = [new_segments[index].raw for index in unmatched_new]
            old_raws = [statement.raw for statement in unmatched_old]
            matcher = difflib.SequenceMatcher(None, old_raws, new_raws, autojunk=False)
            for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                old_block = unmatched_old[i1:i2]
                new_block = unmatched_new[j1:j2]
                if tag == "equal":
                    for old_statement, new_index in zip(old_block, new_block):
                        ids[new_index] = old_statement.statement_id
                        consumed_old_ids.add(old_statement.statement_id)
                elif tag == "replace":
                    # Edited statements occupy the same slots; pair them by
                    # ordinal. Surplus new statements get fresh identities.
                    for offset, new_index in enumerate(new_block):
                        if offset < len(old_block):
                            ids[new_index] = old_block[offset].statement_id
                            consumed_old_ids.add(old_block[offset].statement_id)
                        else:
                            ids[new_index] = self._next_statement_id()
                elif tag == "insert":
                    for new_index in new_block:
                        ids[new_index] = self._next_statement_id()
                elif tag == "delete":
                    # Removed statements simply retire their identity.
                    pass

        for index in unmatched_new:
            if ids[index] is None:
                ids[index] = self._next_statement_id()
        return [cast(int, statement_id) for statement_id in ids]

    def apply_edit(
        self, start: int, end: int, replacement: str
    ) -> IncrementalParseResult:
        """Apply one edit to the last confirmed text and update incrementally.

        Args:
            start: Start offset of the replaced range in the current text.
            end: End offset of the replaced range in the current text.
            replacement: The replacement text (``""`` deletes the range).

        Returns:
            The new confirmed :class:`IncrementalParseResult`.
        """
        if self._result is None:
            raise RuntimeError(
                "Call IncrementalParser.parse() before apply_edit()."
            )
        old_text = self._result.text
        if start < 0 or end < start or end > len(old_text):
            raise ValueError(
                f"Edit range [{start}, {end}) is outside the current text "
                f"(length {len(old_text)})."
            )
        new_text = old_text[:start] + replacement + old_text[end:]
        return self.update(
            new_text, edits=[Edit(start=start, end=end, replacement=replacement)]
        )

    def update(
        self,
        new_sql: str,
        edits: Optional[Sequence[Edit]] = None,
    ) -> IncrementalParseResult:
        """Update the parse to ``new_sql`` reusing unchanged statements.

        If ``edits`` is not supplied, the changed ranges are detected with a
        character diff against the last confirmed text. Edit ranges are then
        mapped onto real statement groups using the previous parse structure
        (and the dialect lexer/parser): edits inside a string or comment only
        affect their containing statement, while an edit touching a real
        separator pulls both neighbouring statements into the reparse range.

        Args:
            new_sql: The full new file contents.
            edits: Optional explicit edits in coordinates of the previous
                confirmed text. When omitted, edits are derived by diffing.

        Returns:
            The new confirmed :class:`IncrementalParseResult`.
        """
        if self._result is None:
            return self.parse(new_sql)

        previous = self._result
        old_text = previous.text
        self._round += 1
        round_number = self._round

        offset_map = _OffsetMap(old_text, new_sql)
        if edits is None:
            edit_intervals = offset_map.changed_old_intervals()
        else:
            edit_intervals = [(edit.start, edit.end) for edit in edits]

        old_groups = _build_groups(previous.root)
        affected = self._classify_affected_groups(old_groups, edit_intervals)
        ranges = self._merge_group_ranges(affected, len(old_groups))

        try:
            root, assembly_violations = self._assemble_incremental(
                new_text=new_sql,
                offset_map=offset_map,
                old_groups=old_groups,
                ranges=ranges,
            )
            result = self._make_result(
                text=new_sql,
                root=root,
                violations=assembly_violations,
                round_number=round_number,
                previous=previous,
            )
        except Exception:
            # Any unexpected assembly issue must not leave the caller with a
            # broken tree: fall back to a complete, correct re-parse while
            # still carrying statement identities across by alignment.
            result = self._parse_full_result(
                new_sql, round_number=round_number, previous=previous
            )

        self._result = result
        return result

    def edit(
        self,
        new_sql: str,
        edits: Optional[Sequence[Edit]] = None,
    ) -> IncrementalParseResult:
        """Alias for :meth:`update` describing a file edit."""
        return self.update(new_sql, edits=edits)

    @staticmethod
    def _classify_affected_groups(
        groups: Sequence[_Group], edit_intervals: Sequence[tuple[int, int]]
    ) -> set[int]:
        """Return the indices of groups touched by the given old-coordinate edits."""
        affected: set[int] = set()
        # Flatten top-level items with their group and syntactic role.
        items: list[tuple[BaseSegment, int, int, int, str]] = []
        for group in groups:
            for item in group.items:
                start, end = _segment_span(item)
                if item.is_type("statement_terminator"):
                    kind = "terminator"
                elif item.is_type("statement"):
                    kind = "statement"
                elif item.is_type("comment"):
                    kind = "comment"
                else:
                    kind = "other"
                items.append((item, group.index, start, end, kind))

        for edit_start, edit_end in edit_intervals:
            for _item, group_index, item_start, item_end, kind in items:
                if not _intervals_overlap(
                    edit_start, edit_end, item_start, item_end
                ):
                    continue
                affected.add(group_index)
                if kind == "terminator":
                    # A real separator changed: the statement before it (the
                    # terminator's own group) and the statement/trivia group
                    # after it must be reprocessed together, because the
                    # boundary itself can change statement splitting.
                    affected.add(group_index + 1)

            # Point edits (pure insertions) can land exactly on a group edge
            # without overlapping a sized item; make sure the containing and
            # adjacent groups are considered.
            if edit_start == edit_end:
                for group in groups:
                    if group.start <= edit_start <= group.end:
                        affected.add(group.index)
        return affected

    @staticmethod
    def _merge_group_ranges(
        affected: set[int], group_count: int
    ) -> list[tuple[int, int]]:
        """Merge affected group indices into inclusive contiguous ranges."""
        if not affected:
            return []
        ordered = sorted(index for index in affected if 0 <= index < group_count)
        ranges: list[tuple[int, int]] = []
        range_start = ordered[0]
        range_end = ordered[0]
        for index in ordered[1:]:
            if index == range_end + 1:
                range_end = index
            else:
                ranges.append((range_start, range_end))
                range_start = range_end = index
        ranges.append((range_start, range_end))
        return ranges

    def _assemble_incremental(
        self,
        *,
        new_text: str,
        offset_map: _OffsetMap,
        old_groups: Sequence[_Group],
        ranges: Sequence[tuple[int, int]],
    ) -> tuple[BaseSegment, list[SQLBaseError]]:
        """Build the new root by splicing reused groups and re-parsed ranges."""
        new_templated_file = TemplatedFile.from_string(new_text)
        affected_groups = {
            group_index
            for range_start, range_end in ranges
            for group_index in range(range_start, range_end + 1)
        }
        range_starts = {
            range_start: (range_start, range_end)
            for range_start, range_end in ranges
        }
        violations: list[SQLBaseError] = []
        new_children: list[BaseSegment] = []

        for group in old_groups:
            group_index = group.index
            if group_index in range_starts:
                range_start, range_end = range_starts[group_index]
                chunk_children = self._reparse_range(
                    old_groups=old_groups,
                    range_start=range_start,
                    range_end=range_end,
                    offset_map=offset_map,
                    new_text=new_text,
                    new_templated_file=new_templated_file,
                    violations=violations,
                )
                new_children.extend(chunk_children)
                continue

            if group_index in affected_groups:
                # Interior group of a range: its items are supplied by the
                # chunk parse for the whole range.
                continue

            # Unchanged group: reuse its top-level items, rebased by the
            # constant offset shift of this group in the new text.
            group_delta = offset_map.old_to_new(group.start) - group.start
            for item in group.items:
                new_children.append(
                    rebase_tree(item, new_templated_file, group_delta)
                )

        # The chunk parses drop their own end-of-file marker; ensure the
        # assembled file has exactly one global EOF at the new end. This also
        # covers ranges which absorbed the previous EOF group.
        if not new_children or not isinstance(new_children[-1], EndOfFile):
            new_children.append(
                EndOfFile(
                    pos_marker=PositionMarker.from_point(
                        len(new_text), len(new_text), new_templated_file
                    )
                )
            )

        root = self._root_cls(tuple(new_children), fname=self.fname)
        # Strong integrity check: the assembled tree must cover the new text
        # exactly, just like a parser-produced root.
        assembled_raw = "".join(child.raw for child in root.segments)
        if assembled_raw != new_text:
            raise SQLParseError(
                "Incremental assembly completeness check failed.", segment=None
            )
        _tf, lex_segments, _lex_violations = self._lex_text(new_text)
        check_still_complete(lex_segments, (root,), ())

        return root, violations

    def _reparse_range(
        self,
        *,
        old_groups: Sequence[_Group],
        range_start: int,
        range_end: int,
        offset_map: _OffsetMap,
        new_text: str,
        new_templated_file: TemplatedFile,
        violations: list[SQLBaseError],
    ) -> list[BaseSegment]:
        """Parse the new-text slice corresponding to one affected group range."""
        old_start = old_groups[range_start].start
        old_end = old_groups[range_end].end
        chunk_start = offset_map.old_to_new(old_start)
        chunk_end = offset_map.old_to_new(old_end, right=True)
        chunk_text = new_text[chunk_start:chunk_end]

        chunk_templated_file = TemplatedFile.from_string(chunk_text)
        chunk_segments, lex_errors = self._lexer.lex(chunk_templated_file)
        violations.extend(lex_errors)
        chunk_root, parse_errors = self._parse_tokens(tuple(chunk_segments))
        violations.extend(parse_errors)
        if chunk_root is None:
            raise SQLParseError(
                f"Failed to re-parse affected range [{chunk_start}, {chunk_end}).",
                segment=None,
            )

        rebased_children: list[BaseSegment] = []
        for child in chunk_root.segments:
            if isinstance(child, EndOfFile):
                # The global end-of-file marker belongs to the whole file;
                # chunk markers are dropped; the assembler adds the single
                # global EOF for the new file.
                continue
            rebased_child = rebase_tree(child, new_templated_file, chunk_start)
            rebased_children.append(rebased_child)
        return rebased_children


# Descriptive session-style alias for callers which think of the object as a
# stateful incremental parse session.
IncrementalParseSession = IncrementalParser
