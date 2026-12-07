"""Tests for statement-aware incremental parsing and reuse.

These tests cover the batch SQL maintenance workflow: editing one segment of
a long file and reusing unchanged statements from the previous confirmed
parse, with ranges derived from real statement boundaries (so semicolons in
strings/comments and real separators are handled correctly by the parser
rather than by the caller).
"""

from __future__ import annotations

import pytest

import sqlfluff
from sqlfluff.core import FluffConfig, Linter
from sqlfluff.core.parser import (
    Edit,
    IncrementalParser,
    IncrementalParseResult,
    IncrementalStatement,
    Lexer,
    Parser,
)


BASE_SQL = "SELECT 'abc';\nSELECT 2;\n"
STRING_SEMICOLON_SQL = "SELECT 'abc;';\nSELECT 2;\n"
SEPARATOR_REPLACED_SQL = "SELECT 'abc;';;\nSELECT 2;\n"


@pytest.fixture()
def session() -> IncrementalParser:
    """Return a fresh ANSI incremental parser session."""
    return IncrementalParser(dialect="ansi")


def test_baseline_reports_two_statements_with_positions(
    session: IncrementalParser,
) -> None:
    """The initial full parse exposes both statements and their offsets."""
    result = session.parse(BASE_SQL)

    assert isinstance(result, IncrementalParseResult)
    assert result.statement_count == 2
    assert [statement.id for statement in result.statements] == [1, 2]
    assert [statement.raw for statement in result.statements] == [
        "SELECT 'abc'",
        "SELECT 2",
    ]
    assert result.statements[0].start_offset == 0
    assert result.statements[1].start_offset == 14
    assert result.statements[1].position().as_dict() == {
        "start_offset": 14,
        "end_offset": 22,
        "line_no": 2,
        "line_pos": 1,
    }
    assert not result.violations
    # The assembled root covers the whole input exactly.
    assert "".join(segment.raw for segment in result.root.segments) == BASE_SQL


def test_semicolon_inside_string_reuses_shifted_second_statement(
    session: IncrementalParser,
) -> None:
    """A semicolon inside a string only re-parses statement one; two shifts."""
    first = session.parse(BASE_SQL)
    second_id = first.statements[1].id
    second_old_offset = first.statements[1].start_offset

    updated = session.update(STRING_SEMICOLON_SQL)

    # The embedded semicolon is part of the string literal: still two
    # real statements and the first statement now contains 'abc;'.
    assert updated.statement_count == 2
    assert updated.statements[0].raw == "SELECT 'abc;'"
    assert updated.statements[0].start_offset == 0

    # The untouched second statement keeps its identity and is reused.
    second = updated.statements[1]
    assert isinstance(second, IncrementalStatement)
    assert second.id == second_id == 2
    assert second.origin == "reused"
    assert second.raw == "SELECT 2"

    # One character was inserted before it (the semicolon inside the string),
    # so its current offset moves by exactly one and the marker agrees.
    assert second_old_offset == 14
    assert second.start_offset == 15
    assert second.pos_marker is not None
    assert second.pos_marker.source_slice.start == 15
    assert second.position().start_offset == 15
    assert second.line_no == 2
    assert second.line_pos == 1
    assert updated.reused_count == 1
    assert updated.reparsed_count == 1
    assert not updated.violations
    assert "".join(segment.raw for segment in updated.root.segments) == (
        STRING_SEMICOLON_SQL
    )

    # Identity lookup by the stable id returns the same record.
    assert updated.statement_by_id(second_id) is second
    assert session.result is updated


def test_replacing_real_separator_reprocesses_both_neighbours(
    session: IncrementalParser,
) -> None:
    """Replacing a real separator expands the range to both adjacent statements."""
    session.parse(STRING_SEMICOLON_SQL)

    updated = session.update(SEPARATOR_REPLACED_SQL)

    # Replacing the genuine separator between the two statements (one ';'
    # becomes ';;') expands the reparse range to both neighbouring statements.
    assert updated.statement_count == 2
    assert [statement.origin for statement in updated.statements] == [
        "reparsed",
        "reparsed",
    ]
    assert updated.reused_count == 0
    assert updated.reparsed_count == 2
    # Identities survive the boundary change by ordinal alignment.
    assert [statement.id for statement in updated.statements] == [1, 2]
    # The extra separator character shifts the second statement again.
    assert updated.statements[1].start_offset == 16
    assert updated.statements[1].position().line_no == 2
    assert not updated.violations

    # The assembled tree is exactly what a full fresh parse would produce.
    fresh = _fresh_root(SEPARATOR_REPLACED_SQL)
    assert _signature(updated.root) == _signature(fresh)


COMMENT_SQL = (
    "-- head comment\n"
    "SELECT 1;\n"
    "-- between comment\n"
    "SELECT 2;\n"
    "-- tail comment\n"
)
COMMENT_EDITED_SQL = (
    "-- head comment\n"
    "SELECT 1;\n"
    "-- between comment edited\n"
    "SELECT 2;\n"
    "-- tail comment\n"
)


def test_comment_edit_keeps_statement_comment_attribution(
    session: IncrementalParser,
) -> None:
    """Editing a comment keeps it attached to its original statement group."""
    first = session.parse(COMMENT_SQL)
    second_id = first.statements[1].id
    assert [statement.comments[0].raw for statement in first.statements] == [
        "-- head comment",
        "-- between comment",
    ]

    updated = session.update(COMMENT_EDITED_SQL)

    assert updated.statement_count == 2
    # The comment between the statements stays attributed to the second
    # statement; the head comment stays with the first.
    assert updated.statements[0].comments[0].raw == "-- head comment"
    assert updated.statements[1].comments[0].raw == "-- between comment edited"
    assert updated.statements[1].id == second_id

    # Only the group owning the edited comment is re-parsed; the first
    # statement (and its head comment) is reused at its unchanged offset.
    assert updated.statements[0].origin == "reused"
    assert updated.statements[0].start_offset == 16
    assert updated.statements[1].origin == "reparsed"
    # The edited comment grew by seven characters before statement two.
    assert updated.statements[1].start_offset == 52

    # Document order in the assembled root preserves the relative ownership:
    # the edited comment remains strictly between statement one and two.
    child_types = [child.get_type() for child in updated.root.segments]
    child_raws = [child.raw for child in updated.root.segments]
    comment_idx = child_raws.index("-- between comment edited")
    stmt_indices = [
        index
        for index, child in enumerate(updated.root.segments)
        if child.is_type("statement")
    ]
    assert len(stmt_indices) == 2
    assert stmt_indices[0] < comment_idx < stmt_indices[1]
    assert child_types[comment_idx] == "inline_comment"
    # The tail comment remains after statement two as the final trivia run
    # (comment, newline, EOF are the last root children).
    tail_comment_index = child_raws.index("-- tail comment")
    assert stmt_indices[1] < tail_comment_index
    assert child_raws[tail_comment_index + 1] == "\n"
    assert not updated.violations
    assert _signature(updated.root) == _signature(_fresh_root(COMMENT_EDITED_SQL))


def test_comment_only_edit_does_not_move_attribution_to_neighbours(
    session: IncrementalParser,
) -> None:
    """A head-comment length edit shifts later offsets without reattaching."""
    session.parse(COMMENT_SQL)
    # A purely textual adjustment of the head comment length shifts nothing
    # before statement one; the between/tail comments keep their places.
    edited_head = COMMENT_SQL.replace(
        "-- head comment\n", "-- head comment with more text\n", 1
    )
    updated = session.update(edited_head)

    assert updated.statement_count == 2
    assert updated.statements[0].comments[0].raw == (
        "-- head comment with more text"
    )
    assert updated.statements[1].comments[0].raw == "-- between comment"
    # Statement two moved by the length delta of the head comment edit.
    head_delta = len("-- head comment with more text") - len("-- head comment")
    assert updated.statements[1].start_offset == 45 + head_delta
    assert _signature(updated.root) == _signature(_fresh_root(edited_head))


def test_consecutive_edits_chain_from_last_confirmed_result(
    session: IncrementalParser,
) -> None:
    """Each update builds on the previous confirmed result and keeps identities."""
    first = session.parse(COMMENT_SQL)
    ids_after_first = [statement.id for statement in first.statements]

    second = session.update(COMMENT_EDITED_SQL)
    assert [statement.id for statement in second.statements] == ids_after_first

    third_sql = (
        "-- head comment changed too\n"
        "SELECT 1;\n"
        "-- between comment edited\n"
        "SELECT 2;\n"
        "-- tail comment\n"
    )
    third = session.update(third_sql)
    assert [statement.id for statement in third.statements] == ids_after_first
    # Round three edits the head comment: statement one is re-parsed, while
    # statement two (unchanged since round two) is reused and rebased.
    origins = [statement.origin for statement in third.statements]
    assert origins == ["reparsed", "reused"]
    assert third.statements[1].raw == "SELECT 2"
    assert third.statements[1].start_offset == 64
    assert third.round == 3
    assert _signature(third.root) == _signature(_fresh_root(third_sql))

    # The session keeps serving the latest confirmed result.
    assert session.result is third
    assert session.statements is third.statements


def test_apply_edit_uses_explicit_offsets(session: IncrementalParser) -> None:
    """The explicit edit entry point applies a range and updates incrementally."""
    first = session.parse(BASE_SQL)
    second_id = first.statements[1].id

    updated = session.apply_edit(8, 11, "abc;")

    assert isinstance(updated, IncrementalParseResult)
    assert updated.text == STRING_SEMICOLON_SQL
    assert updated.statement_count == 2
    assert updated.statements[1].id == second_id
    assert updated.statements[1].start_offset == 15
    assert updated.statements[0].raw == "SELECT 'abc;'"

    # The Edit value object validates ranges.
    with pytest.raises(ValueError):
        Edit(start=10, end=3, replacement="x")
    assert Edit(8, 11, "abc;").length_delta == 1


def test_update_without_prior_parse_starts_baseline() -> None:
    """Updating a fresh session performs the baseline full parse."""
    session = IncrementalParser(dialect="ansi")
    result = session.update(BASE_SQL)
    assert result.statement_count == 2
    assert all(statement.origin == "initial" for statement in result.statements)


def test_unchanged_update_preserves_identities_and_positions(
    session: IncrementalParser,
) -> None:
    """An identical update reuses every statement with stable ids/positions."""
    first = session.parse(BASE_SQL)
    ids = [statement.id for statement in first.statements]
    offsets = [statement.start_offset for statement in first.statements]

    second = session.update(BASE_SQL)
    assert [statement.id for statement in second.statements] == ids
    assert [statement.start_offset for statement in second.statements] == offsets
    assert second.statement_count == 2


@pytest.mark.parametrize("dialect", ["ansi", "postgres", "mysql", "sqlite"])
def test_string_semicolon_scenario_across_dialects(dialect: str) -> None:
    """The string-semicolon reuse scenario works across supported dialects."""
    session = IncrementalParser(dialect=dialect)
    session.parse(BASE_SQL)
    updated = session.update(STRING_SEMICOLON_SQL)

    assert updated.statement_count == 2
    assert [statement.id for statement in updated.statements] == [1, 2]
    assert updated.statements[1].start_offset == 15
    assert _signature(updated.root) == _signature(
        _fresh_root(STRING_SEMICOLON_SQL, dialect=dialect)
    )


def test_assembled_root_is_usable_by_downstream_linter(
    session: IncrementalParser,
) -> None:
    """A lint run can crawl the assembled root with rebased positions."""
    session.parse(BASE_SQL)
    updated = session.update(STRING_SEMICOLON_SQL)

    config = FluffConfig.from_kwargs(dialect="ansi")
    linter = Linter(config=config)
    # The reused tree with rebased markers must crawl and lint like a
    # parser-produced tree without errors.
    violations = linter.lint(updated.root, config=config)
    assert isinstance(violations, list)


def test_session_accepts_a_shared_config() -> None:
    """A session can be built from an existing FluffConfig like Linter/Parser."""
    config = FluffConfig.from_kwargs(dialect="postgres")
    session = IncrementalParser(config=config)
    result = session.parse(BASE_SQL)
    assert result.dialect == "postgres"
    assert result.statement_count == 2

    with pytest.raises(ValueError):
        IncrementalParser(dialect="ansi", config=config)


def test_appending_statement_reuses_all_previous_statements(
    session: IncrementalParser,
) -> None:
    """An edit at end-of-file only reprocesses the new trailing group."""
    session.parse(STRING_SEMICOLON_SQL)
    appended = STRING_SEMICOLON_SQL + "SELECT 3;\n"

    updated = session.update(appended)

    assert updated.statement_count == 3
    assert [statement.id for statement in updated.statements] == [1, 2, 3]
    assert [statement.origin for statement in updated.statements] == [
        "reused",
        "reused",
        "reparsed",
    ]
    assert updated.statements[1].start_offset == 15
    assert updated.statements[2].start_offset == 25
    assert _signature(updated.root) == _signature(_fresh_root(appended))


def test_semicolon_inside_block_comment_is_not_a_separator(
    session: IncrementalParser,
) -> None:
    """A semicolon in a block comment stays part of the comment token."""
    old_sql = "SELECT 1; /* ; fake */\nSELECT 2;\n"
    new_sql = "SELECT 1; /* ; fake changed */\nSELECT 2;\n"
    first = session.parse(old_sql)

    updated = session.update(new_sql)

    assert updated.statement_count == 2
    assert updated.statements[0].raw == "SELECT 1"
    assert updated.statements[1].id == first.statements[1].id
    assert updated.statements[1].start_offset == (
        first.statements[1].start_offset + len(" changed")
    )
    assert _signature(updated.root) == _signature(_fresh_root(new_sql))


def test_empty_file_then_first_statement(session: IncrementalParser) -> None:
    """The session handles an empty baseline and a first later edit."""
    empty = session.parse("")
    assert empty.statement_count == 0

    updated = session.update("SELECT 1;\n")
    assert updated.statement_count == 1
    assert updated.statements[0].raw == "SELECT 1"
    assert "".join(segment.raw for segment in updated.root.segments) == (
        "SELECT 1;\n"
    )


def test_existing_parse_entry_points_are_unchanged() -> None:
    """The public ``sqlfluff.parse`` and core ``Parser`` entries still work."""
    # The public simple API still parses the edited file.
    record = sqlfluff.parse(STRING_SEMICOLON_SQL, dialect="ansi")
    assert isinstance(record, dict) and record

    # The core Parser entry point still accepts lexed segments directly.
    config = FluffConfig.from_kwargs(dialect="ansi")
    segments, lex_errors = Lexer(config=config).lex(STRING_SEMICOLON_SQL)
    assert lex_errors == []
    root = Parser(config=config).parse(tuple(segments))
    assert root is not None
    assert root.type == "file"


def _fresh_root(sql: str, dialect: str = "ansi"):
    config = FluffConfig.from_kwargs(dialect=dialect)
    parsed = Linter(config=config).parse_string(sql)
    variant = parsed.root_variant()
    assert variant is not None and variant.tree is not None
    return variant.tree


def _signature(root) -> list[tuple[str, str, int | None, int | None]]:
    """Flatten a tree to ``(type, raw, start, stop)`` for equivalence checks."""
    signature: list[tuple[str, str, int | None, int | None]] = []

    def walk(segment) -> None:
        marker = segment.pos_marker
        signature.append(
            (
                segment.get_type(),
                segment.raw,
                marker.source_slice.start if marker is not None else None,
                marker.source_slice.stop if marker is not None else None,
            )
        )
        for child in segment.segments:
            walk(child)

    walk(root)
    return signature
