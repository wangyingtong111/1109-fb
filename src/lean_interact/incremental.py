"""
**Module:** `lean_interact.incremental`

Incremental checking of Lean exercise / lemma files.

The :class:`IncrementalChecker` keeps a persistent, content-addressed record of the
top-level blocks of a Lean file together with the proof result of every declaration
they contain. On a new revision it only re-sends the blocks that may have changed
semantically and the blocks that (transitively) depend on them. Blocks that are
provably unaffected keep their previous conclusion, while the report always tells
those reused conclusions apart from freshly checked ones and from content that has
not been checked yet.

Design highlights:

- Blocks are split with a Lean-aware tokenizer (strings, char literals and nested
  comments are opaque, parentheses / brackets delimit nesting).
- Each block has a stable identity derived from its comment-insensitive content, so
  deleting a declaration and later re-adding an identical one is detected instead of
  being treated as an unrelated new declaration.
- Dependency edges are recovered from the constants reported by the REPL for each
  declaration (signature, type and value).
- The number of live Lean environments on the server is bounded: only the
  environments needed to resume the current revision are kept, old-revision states
  are pruned, and the server is restarted to rebuild a prefix when necessary.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import asdict, dataclass, field
from enum import Enum
from os import PathLike
from pathlib import Path

from lean_interact.config import LeanREPLConfig
from lean_interact.interface import (
    Command,
    CommandResponse,
    DeclarationInfo,
    FileCommand,
    LeanError,
    Message,
    Pos,
)
from lean_interact.server import AutoLeanServer
from lean_interact.sessioncache import ReplaySessionCache
from lean_interact.utils import remove_lean_comments


class BlockKind(str, Enum):
    """Kind of a top-level block."""

    DECLARATION = "declaration"
    """A block producing at least one Lean declaration."""

    OTHER = "other"
    """A block without declarations (``import``, ``open``, ``set_option``, ...)."""


class CheckStatus(str, Enum):
    """Conclusion of checking a single declaration."""

    VALID = "valid"
    """No error and no ``sorry``."""

    SORRY = "sorry"
    """Elaborates without error but contains a ``sorry``."""

    ERROR = "error"
    """At least one error message intersects the declaration."""


@dataclass(frozen=True, kw_only=True)
class Block:
    """A top-level Lean block (one or several commands)."""

    block_id: str
    """Stable identifier derived from the comment-insensitive block content."""

    kind: BlockKind
    raw_text: str
    """Exact source text of the block, including comments."""

    start_line: int
    """1-based line of the first character of the block."""

    end_line: int
    """1-based line of the last character of the block."""

    content_hash: str
    """Hash of the normalized, comment-insensitive content."""


@dataclass(frozen=True, kw_only=True)
class Diagnostic:
    """A serializable Lean diagnostic attached to a declaration."""

    severity: str
    data: str
    start_line: int
    start_column: int
    end_line: int | None
    end_column: int | None

    @classmethod
    def from_message(cls, message: Message) -> "Diagnostic":
        return cls(
            severity=message.severity,
            data=message.data,
            start_line=message.start_pos.line,
            start_column=message.start_pos.column,
            end_line=message.end_pos.line if message.end_pos is not None else None,
            end_column=message.end_pos.column if message.end_pos is not None else None,
        )


@dataclass(kw_only=True)
class DeclarationResult:
    """Proof result of a single declaration in a given revision."""

    name: str
    """Full Lean name of the declaration."""

    block_id: str
    status: CheckStatus
    revision: str
    """Revision label for which the result was produced."""

    checked: bool = True
    """``False`` when the declaration is known to exist but has not been checked yet."""

    reused_from: str | None = None
    """Revision whose conclusion was reused without re-running Lean."""

    reintroduced: bool = False
    """``True`` when the identical block was removed in an earlier revision and added back."""

    diagnostics: list[Diagnostic] = field(default_factory=list)
    dependencies: frozenset[str] = frozenset()
    start_line: int
    end_line: int

    @property
    def is_valid(self) -> bool:
        return self.checked and self.status is CheckStatus.VALID


@dataclass(kw_only=True)
class IncrementalReport:
    """Result of an incremental check run."""

    revision_label: str
    path: str
    blocks: dict[str, Block]
    declarations: dict[str, DeclarationResult]
    """All declarations of the current revision, keyed by full Lean name."""

    checked_names: list[str] = field(default_factory=list)
    """Declarations actually sent to Lean during this run, in file order."""

    reused_names: list[str] = field(default_factory=list)
    """Declarations whose stored conclusion was reused, in file order."""

    unchecked_names: list[str] = field(default_factory=list)
    """Declarations that could not be checked in this run."""

    removed_names: list[str] = field(default_factory=list)
    """Declarations present in the previous revision but absent now."""

    reintroduced_names: list[str] = field(default_factory=list)
    """Identical blocks deleted earlier and added back in this revision."""

    lean_requests: int = 0
    """Number of REPL ``Command`` / ``FileCommand`` requests issued this run."""

    @property
    def affected(self) -> list[DeclarationResult]:
        """Declarations that were re-checked in this run."""
        return [self.declarations[name] for name in self.checked_names]

    @property
    def unaffected(self) -> list[DeclarationResult]:
        """Declarations whose previous conclusion was provably still valid."""
        return [self.declarations[name] for name in self.reused_names]

    @property
    def unchecked(self) -> list[DeclarationResult]:
        return [self.declarations[name] for name in self.unchecked_names]

    def errors(self) -> list[DeclarationResult]:
        return [r for r in self.declarations.values() if r.checked and r.status is CheckStatus.ERROR]

    def warnings(self) -> list[DeclarationResult]:
        """Declarations with at least one current warning (fresh run only)."""
        return [
            r
            for r in self.declarations.values()
            if r.checked and any(d.severity == "warning" for d in r.diagnostics)
        ]

    def to_dict(self) -> dict:
        def encode(value):
            if isinstance(value, Enum):
                return value.value
            if isinstance(value, frozenset):
                return sorted(value)
            if isinstance(value, Block):
                data = asdict(value)
                data["kind"] = value.kind.value
                return data
            if isinstance(value, (Diagnostic, DeclarationResult)):
                data = asdict(value)
                for key, item in list(data.items()):
                    if isinstance(item, Enum):
                        data[key] = item.value
                    elif isinstance(item, frozenset):
                        data[key] = sorted(item)
                return data
            raise TypeError(f"Cannot serialize {type(value)!r}")

        return {
            "revision": self.revision_label,
            "path": self.path,
            "blocks": {key: encode(block) for key, block in self.blocks.items()},
            "declarations": {key: encode(result) for key, result in self.declarations.items()},
            "checked_names": self.checked_names,
            "reused_names": self.reused_names,
            "unchecked_names": self.unchecked_names,
            "removed_names": self.removed_names,
            "reintroduced_names": self.reintroduced_names,
            "lean_requests": self.lean_requests,
        }


_NORMALIZE_WS = re.compile(r"\s+")


def _normalize_content(text: str) -> str:
    """Strip comments and collapse whitespace to get a comment-insensitive identity."""
    without_comments = remove_lean_comments(text)
    if without_comments is None:
        without_comments = text
    return _NORMALIZE_WS.sub(" ", without_comments).strip()


def _content_id(normalized: str) -> str:
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def split_top_level_blocks(source: str) -> list[tuple[str, int, int]]:
    """Split Lean source into top-level blocks.

    Returns ``(raw_text, start_line, end_line)`` triples. A block ends at the first
    top-level command boundary: a ``;`` at column 0, or a new command keyword starting
    at column 0 after the previous command has terminated. Continuation lines
    (indented tactic blocks, parenthesised expressions, ...) stay attached to the
    command they belong to. Strings, character literals and nested comments are opaque.
    """
    command_starters = {
        "import",
        "open",
        "export",
        "namespace",
        "end",
        "section",
        "variable",
        "universe",
        "set_option",
        "initialize",
        "builtin_initialize",
        "register",
        "add_decl_doc",
        "run_cmd",
        "exec",
        "#eval",
        "#check",
        "#reduce",
        "#print",
        "#synth",
        "#unify",
        "def",
        "noncomputable",
        "abbrev",
        "theorem",
        "lemma",
        "example",
        "instance",
        "structure",
        "class",
        "inductive",
        "coinductive",
        "opaque",
        "axiom",
        "constant",
        "notation",
        "macro",
        "elab",
        "syntax",
        "declare_syntax_cat",
        "scoped",
        "local",
        "global",
        "attribute",
        "protected",
        "private",
        "partial",
        "unsafe",
        "meta",
        "mutual",
        "where",
    }

    blocks: list[tuple[str, int, int]] = []
    depth = 0
    block_start = 0
    line = 1
    block_start_line = 1
    index = 0
    length = len(source)
    nested_comment_depth = 0
    line_start = True

    def push(end_index: int, end_line: int) -> None:
        raw = source[block_start:end_index]
        if raw.strip():
            trailing_newlines = len(raw) - len(raw.rstrip("\r\n"))
            blocks.append((raw, block_start_line, end_line - trailing_newlines))

    while index < length:
        char = source[index]
        next_char = source[index + 1] if index + 1 < length else ""

        if char == "\n":
            line += 1
            line_start = True
            column = 0
            index += 1
            continue

        if line_start and char not in (" ", "\t", "\r"):
            # A column-0 token. Detect a new top-level command boundary, but not the
            # very first token of the file.
            if index > block_start and depth == 0 and nested_comment_depth == 0:
                token_match = re.match(r"[A-Za-z_#@][A-Za-z0-9_'.]*", source[index:])
                token = token_match.group(0) if token_match else ""
                if char == ";":
                    push(index + 1, line)
                    index += 1
                    block_start = index
                    block_start_line = line
                    line_start = False
                    continue
                if token in command_starters:
                    push(index, line)
                    block_start = index
                    block_start_line = line
            line_start = False

        if line_start and char in (" ", "\t", "\r"):
            index += 1
            continue

        if nested_comment_depth > 0:
            if char == "-" and next_char == "/":
                nested_comment_depth += 1
                index += 2
                continue
            if char == "/" and next_char == "-":
                nested_comment_depth -= 1
                index += 2
                continue
            index += 1
            continue

        if char == "/" and next_char == "-":
            nested_comment_depth = 1
            index += 2
            continue

        if char == "-" and next_char == "-":
            newline = source.find("\n", index)
            if newline == -1:
                index = length
            else:
                line += source[index:newline].count("\n")
                index = newline
            continue

        if char == '"':
            index += 1
            while index < length:
                current = source[index]
                if current == "\\":
                    index += 2
                    continue
                if current == '"':
                    index += 1
                    break
                index += 1
            continue

        if char == "'":
            index += 1
            while index < length:
                current = source[index]
                if current == "\\":
                    index += 2
                    continue
                if current == "'":
                    index += 1
                    break
                index += 1
            continue

        if char in "([{":
            depth += 1
            index += 1
            continue

        if char in ")]}":
            depth = max(0, depth - 1)
            index += 1
            continue

        line_start = False
        index += 1

    push(length, line)
    return blocks


def parse_blocks(source: str) -> list[Block]:
    """Parse Lean source into :class:`Block` objects."""
    parsed: list[Block] = []
    for raw_text, start_line, end_line in split_top_level_blocks(source):
        normalized = _normalize_content(raw_text)
        block_id = _content_id(normalized)
        parsed.append(
            Block(
                block_id=block_id,
                kind=BlockKind.OTHER,
                raw_text=raw_text,
                start_line=start_line,
                end_line=end_line,
                content_hash=block_id,
            )
        )
    return parsed


@dataclass(kw_only=True)
class _StoredDeclaration:
    """Persistent record of a declaration result."""

    name: str
    block_id: str
    status: str
    revision: str
    dependencies: list[str]
    start_line: int
    end_line: int
    diagnostics: list[dict]


@dataclass(kw_only=True)
class _StoredRevision:
    """Persistent snapshot of one revision of a file."""

    revision: str
    source_hash: str
    block_ids: list[str]
    block_kinds: dict[str, str]
    block_declarations: dict[str, list[str]]
    declarations: dict[str, _StoredDeclaration]
    seen_block_ids: list[str]
    """All block ids ever seen for this file, including deleted ones (insertion order)."""


class IncrementalChecker:
    """Incrementally check the declarations of a Lean file across revisions.

    Args:
        config: A ready-to-use :class:`LeanREPLConfig`.
        storage_path: JSON file used to persist results across runs / processes.
        max_live_environments: Hard bound on the number of environments kept on the
            REPL server. Older checkpoints are pruned and the server is restarted to
            rebuild a prefix when the bound would be exceeded.
        verbose: Forwarded to the REPL calls.
    """

    def __init__(
        self,
        config: LeanREPLConfig,
        storage_path: str | PathLike,
        max_live_environments: int = 32,
        verbose: bool = False,
    ):
        if max_live_environments < 2:
            raise ValueError("`max_live_environments` must be at least 2")
        self.config = config
        self.storage_path = Path(storage_path)
        self.max_live_environments = max_live_environments
        self.verbose = verbose
        self._lock = threading.RLock()
        self._store: dict[str, _StoredRevision] = {}
        self._load()

        self._session_cache = ReplaySessionCache(lazy=True)
        self.server = AutoLeanServer(config=config, session_cache=self._session_cache)
        # block id -> negative session env id, only for blocks of the current revision
        self._checkpoints: dict[str, int] = {}

    # ------------------------------------------------------------------ storage

    def _load(self) -> None:
        if not self.storage_path.exists():
            return
        raw = json.loads(self.storage_path.read_text(encoding="utf-8"))
        for path, data in raw.items():
            declarations = {
                name: _StoredDeclaration(**decl_data)
                for name, decl_data in data["declarations"].items()
            }
            self._store[path] = _StoredRevision(
                revision=data["revision"],
                source_hash=data["source_hash"],
                block_ids=data["block_ids"],
                block_kinds=data["block_kinds"],
                block_declarations=data["block_declarations"],
                declarations=declarations,
                seen_block_ids=data.get("seen_block_ids", list(data["block_ids"])),
            )

    def _save(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {}
        for path, revision in self._store.items():
            payload[path] = {
                "revision": revision.revision,
                "source_hash": revision.source_hash,
                "block_ids": revision.block_ids,
                "block_kinds": revision.block_kinds,
                "block_declarations": revision.block_declarations,
                "seen_block_ids": revision.seen_block_ids,
                "declarations": {
                    name: asdict(decl) for name, decl in revision.declarations.items()
                },
            }
        self.storage_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    def close(self) -> None:
        """Stop the underlying REPL server."""
        with self._lock:
            self.server.kill()

    def __enter__(self) -> "IncrementalChecker":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()
        return False

    # ------------------------------------------------------------- server state

    def _reset_checkpoints(self) -> None:
        """Drop every live environment; the next request rebuilds a fresh prefix."""
        self._session_cache.clear()
        self._checkpoints.clear()

    def _restart_server(self) -> None:
        self._reset_checkpoints()
        self.server.restart(verbose=self.verbose)

    def _prune_checkpoints(self, required_block_id: str) -> None:
        """Keep the number of live environments bounded.

        ``required_block_id`` is the block whose environment is needed next. If it is
        not reachable from the retained checkpoints, the oldest checkpoints are evicted
        from the replay cache. The most recent environments stay live, so an unrelated
        edit at the end of a large file still costs nothing on the next request.
        """
        if len(self._checkpoints) < self.max_live_environments:
            return
        if required_block_id in self._checkpoints:
            return
        ordered_ids = list(self._checkpoints)
        keep = set(ordered_ids[-(self.max_live_environments - 1) :])
        for block_id in ordered_ids:
            if block_id not in keep:
                session_id = self._checkpoints.pop(block_id)
                self._session_cache.remove(session_id)

    def _environment_for(
        self, blocks_in_order: list[Block], target_index: int
    ) -> tuple[int | None, int]:
        """Return the environment to use before elaborating ``blocks[target_index]``.

        Replays the necessary prefix through the (lazy) replay cache. Returns
        ``(env_id_or_none, number_of_new_REPL_requests)``.
        """
        if target_index == 0:
            return None, 0

        prefix_block = blocks_in_order[target_index - 1]
        self._prune_checkpoints(prefix_block.block_id)

        if prefix_block.block_id in self._checkpoints:
            return self._checkpoints[prefix_block.block_id], 0

        # Replay the full prefix through the (lazy) replay cache. Each prefix block
        # becomes its own cached, bounded checkpoint for the rest of this run.
        env_id: int | None = None
        requests = 0
        for index in range(target_index):
            block = blocks_in_order[index]
            if block.block_id in self._checkpoints:
                env_id = self._checkpoints[block.block_id]
                continue
            request = Command(cmd=block.raw_text, env=env_id, declarations=True)
            response = self.server.run(
                request,
                verbose=self.verbose,
                add_to_session_cache=True,
            )
            requests += 1
            if isinstance(response, LeanError):
                raise RuntimeError(f"Lean REPL error while rebuilding prefix: {response.message}")
            env_id = response.env
            self._checkpoints[block.block_id] = env_id
        return env_id, requests

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _declaration_dependencies(declaration: DeclarationInfo) -> frozenset[str]:
        constants = set(declaration.signature.constants)
        if declaration.type is not None:
            constants.update(declaration.type.constants)
        if declaration.value is not None:
            constants.update(declaration.value.constants)
        # Binder names / local variables are not global dependencies.
        constants.discard(declaration.name)
        short_name = declaration.name.split(".")[-1]
        constants.discard(short_name)
        return frozenset(constants)

    @staticmethod
    def _message_in_range(message: Message, start: Pos, finish: Pos) -> bool:
        if message.start_pos < start:
            return False
        if message.end_pos is not None and message.end_pos > finish:
            return False
        return True

    def _status_for(
        self,
        declaration: DeclarationInfo,
        response: CommandResponse,
        line_offset: int = 0,
    ) -> tuple[CheckStatus, list[Diagnostic]]:
        start = declaration.range.start
        finish = declaration.range.finish
        diagnostics = [
            Diagnostic(
                severity=message.severity,
                data=message.data,
                start_line=message.start_pos.line + line_offset,
                start_column=message.start_pos.column,
                end_line=(message.end_pos.line + line_offset) if message.end_pos is not None else None,
                end_column=message.end_pos.column if message.end_pos is not None else None,
            )
            for message in response.messages
            if self._message_in_range(message, start, finish)
        ]
        has_error = any(item.severity == "error" for item in diagnostics)
        if has_error:
            return CheckStatus.ERROR, diagnostics
        has_sorry = any(item.severity == "warning" and "sorry" in item.data for item in diagnostics) or any(
            sorry.start_pos is not None and start <= sorry.start_pos and finish >= (sorry.end_pos or finish)
            for sorry in response.sorries
        )
        if has_sorry:
            return CheckStatus.SORRY, diagnostics
        return CheckStatus.VALID, diagnostics

    # --------------------------------------------------------------------- main

    def check_file(
        self,
        path: str | PathLike,
        source: str | None = None,
        revision_label: str | None = None,
        *,
        force_full: bool = False,
    ) -> IncrementalReport:
        """Check (possibly incrementally) the declarations of a Lean file.

        Args:
            path: Lean file to check. Used as the persistent cache key.
            source: File content. When ``None`` the file is read from disk.
            revision_label: Free-form label (e.g. a commit hash) recorded in results.
                Defaults to the content hash of the source.
            force_full: When ``True`` every block is re-sent while still keeping the
                bounded checkpoint / report machinery. This preserves a full-file call.
        """
        with self._lock:
            return self._check_file_impl(path, source, revision_label, force_full=force_full)

    def check_full_file(
        self, path: str | PathLike, source: str | None = None, revision_label: str | None = None
    ) -> IncrementalReport:
        """Force a full check of every declaration in the file."""
        return self.check_file(path, source, revision_label, force_full=True)

    def run_file_command(self, path: str | PathLike) -> CommandResponse:
        """Retained full-file call: run a single ``FileCommand`` on the whole file.

        This does not touch the incremental state and is useful for cross-checking
        incremental results against a clean Lean session.
        """
        file_path = Path(path).resolve()
        response = self.server.run(FileCommand(path=str(file_path), declarations=True), verbose=self.verbose)
        if isinstance(response, LeanError):
            raise RuntimeError(f"Lean REPL error: {response.message}")
        return response

    def _run_full_file(
        self, file_path: Path, source: str, revision: str, blocks: list[Block]
    ) -> tuple[IncrementalReport, dict[str, _StoredDeclaration], dict[str, list[str]], dict[str, BlockKind], int]:
        """Check the whole file from a clean state, elaborating every block once.

        Each block becomes a bounded checkpoint so a subsequent unchanged revision
        needs zero REPL requests. This is the retained full-file entry point.
        """
        self._reset_checkpoints()
        lean_requests = 0
        env_id: int | None = None
        # A block is elaborated through the same Command path as incremental runs,
        # which guarantees identical status / position semantics.
        responses: list[tuple[Block, CommandResponse]] = []
        for block in blocks:
            self._prune_checkpoints(block.block_id)
            request = Command(cmd=block.raw_text, env=env_id, declarations=True)
            response = self.server.run(request, verbose=self.verbose, add_to_session_cache=True)
            lean_requests += 1
            if isinstance(response, LeanError):
                raise RuntimeError(f"Lean REPL error during full-file check: {response.message}")
            env_id = response.env
            self._checkpoints[block.block_id] = env_id
            responses.append((block, response))

        block_kinds: dict[str, BlockKind] = {block.block_id: BlockKind.OTHER for block in blocks}
        block_decl_names: dict[str, list[str]] = {block.block_id: [] for block in blocks}
        all_declarations: list[tuple[Block, DeclarationInfo, CommandResponse]] = []
        for block, response in responses:
            for declaration in response.declarations:
                block_kinds[block.block_id] = BlockKind.DECLARATION
                block_decl_names[block.block_id].append(declaration.full_name)
                all_declarations.append((block, declaration, response))

        report = IncrementalReport(
            revision_label=revision,
            path=str(file_path),
            blocks={block.block_id: block for block in blocks},
            declarations={},
        )
        stored: dict[str, _StoredDeclaration] = {}
        for block, declaration, response in all_declarations:
            name = declaration.full_name
            block_id = block.block_id
            line_offset = block.start_line - 1
            status, diagnostics = self._status_for(declaration, response, line_offset=line_offset)
            deps = self._declaration_dependencies(declaration)
            result = DeclarationResult(
                name=name,
                block_id=block_id,
                status=status,
                revision=revision,
                checked=True,
                diagnostics=diagnostics,
                dependencies=deps,
                start_line=declaration.range.start.line + line_offset,
                end_line=declaration.range.finish.line + line_offset,
            )
            report.declarations[name] = result
            report.checked_names.append(name)
            stored[name] = _StoredDeclaration(
                name=name,
                block_id=block_id,
                status=status.value,
                revision=revision,
                dependencies=sorted(deps),
                start_line=result.start_line,
                end_line=result.end_line,
                diagnostics=[asdict(diag) for diag in diagnostics],
            )
        report.lean_requests = lean_requests
        return report, stored, block_decl_names, block_kinds, lean_requests

    def _check_file_impl(
        self,
        path: str | PathLike,
        source: str | None,
        revision_label: str | None,
        *,
        force_full: bool,
    ) -> IncrementalReport:
        file_path = Path(path)
        if source is None:
            source = file_path.read_text(encoding="utf-8")
        source_hash = _content_id(_normalize_content(source))
        revision = revision_label or source_hash
        key = str(file_path)

        blocks = parse_blocks(source)
        previous = self._store.get(key)

        if force_full:
            self._reset_checkpoints()
            report, stored_declarations, block_decl_names, block_kinds, lean_requests = self._run_full_file(
                file_path, source, revision, blocks
            )
            report.removed_names = (
                sorted(set(previous.declarations) - set(report.declarations)) if previous is not None else []
            )
            seen_block_ids = list(
                dict.fromkeys(
                    [*(previous.seen_block_ids if previous is not None else []), *(b.block_id for b in blocks)]
                )
            )
            self._store[key] = _StoredRevision(
                revision=revision,
                source_hash=source_hash,
                block_ids=[block.block_id for block in blocks],
                block_kinds={block.block_id: block_kinds[block.block_id].value for block in blocks},
                block_declarations=block_decl_names,
                declarations=stored_declarations,
                seen_block_ids=seen_block_ids,
            )
            self._save()
            return report

        # Block identity diff. Identical content keeps the same block id, including a
        # block that was deleted in between: it matches again instead of looking new.
        previous_ids = set(previous.block_ids) if previous else set()
        changed_block_ids = {block.block_id for block in blocks if block.block_id not in previous_ids}
        if force_full or previous is None:
            changed_block_ids = {block.block_id for block in blocks}

        # A block re-added with identical content after a deletion is always rechecked
        # once and explicitly flagged in the report so its commit can be traced.
        reintroduced_block_ids: set[str] = set()
        if previous is not None:
            current_ids = {block.block_id for block in blocks}
            previous_current_ids = set(previous.block_ids)
            reintroduced_block_ids = {
                block_id
                for block_id in current_ids
                if block_id in previous.seen_block_ids and block_id not in previous_current_ids
            }

        report = IncrementalReport(
            revision_label=revision,
            path=key,
            blocks={block.block_id: block for block in blocks},
            declarations={},
        )

        # Block ids whose content changed (or that were deleted then re-added) and the
        # declaration names directly produced by them in the previous revision.
        directly_changed_blocks = changed_block_ids | reintroduced_block_ids
        stored_block_decl_names: dict[str, list[str]] = (
            dict(previous.block_declarations) if previous is not None else {}
        )
        seed_invalidated_names: set[str] = set()
        if previous is not None:
            for block_id in directly_changed_blocks:
                seed_invalidated_names.update(previous.block_declarations.get(block_id, []))

        # Dependency graph from the previous revision (fresh deps are unknown before
        # running Lean; stored deps are enough to decide which blocks must be re-run).
        dependencies_by_name: dict[str, frozenset[str]] = {}
        if previous is not None:
            for name, stored in previous.declarations.items():
                dependencies_by_name[name] = frozenset(stored.dependencies)

        defined_full_names = set(previous.declarations) if previous is not None else set()
        defined_short_names = {name.split(".")[-1]: name for name in defined_full_names}

        def resolves_to_defined(constant: str) -> str | None:
            if constant in defined_full_names:
                return constant
            return defined_short_names.get(constant)

        invalidated_names = set(seed_invalidated_names)
        frontier = list(invalidated_names)
        while frontier:
            changed = frontier.pop()
            changed_shorts = {changed, changed.split(".")[-1]}
            for name, deps in dependencies_by_name.items():
                if name in invalidated_names:
                    continue
                if any(
                    (dep in changed_shorts and resolves_to_defined(dep) == changed) or dep == changed
                    for dep in deps
                ):
                    invalidated_names.add(name)
                    frontier.append(name)

        # A changed non-declaration block may affect every later block.
        changed_other_block_ids: set[str] = set()
        if previous is not None:
            for block_id in directly_changed_blocks:
                if previous.block_kinds.get(block_id) == BlockKind.OTHER.value:
                    changed_other_block_ids.add(block_id)
        # A brand-new OTHER block that normalizes to empty (pure comment / whitespace)
        # cannot change the environment and must not invalidate later declarations.
        for block in blocks:
            if block.block_id in changed_block_ids and _normalize_content(block.raw_text) == "":
                changed_block_ids.discard(block.block_id)
                directly_changed_blocks.discard(block.block_id)
        changed_other_block_ids = {
            block_id for block_id in changed_other_block_ids if block_id in directly_changed_blocks
        }

        # Map invalidated declarations to the blocks that must be re-sent.
        block_must_run: set[str] = set(directly_changed_blocks)
        if previous is not None:
            for name in invalidated_names:
                block_must_run.add(previous.declarations[name].block_id)

        # Blocks from the first changed OTHER block onwards are all re-sent.
        if changed_other_block_ids:
            other_indices = [
                index for index, block in enumerate(blocks) if block.block_id in changed_other_block_ids
            ]
            for index in range(min(other_indices), len(blocks)):
                block_must_run.add(blocks[index].block_id)

        run_indices = [index for index, block in enumerate(blocks) if block.block_id in block_must_run]
        first_run = min(run_indices) if run_indices else len(blocks)

        # Everything before `first_run` is provably untouched: replay it once to get
        # the starting environment (bounded by the checkpoint cap).
        env_id: int | None = None
        lean_requests = 0
        if first_run > 0:
            env_id, prefix_requests = self._environment_for(blocks, first_run)
            lean_requests += prefix_requests

        block_declarations: dict[str, list[DeclarationInfo]] = {}
        block_kinds: dict[str, BlockKind] = {}
        fresh_results: dict[str, tuple[CheckStatus, list[Diagnostic]]] = {}
        fresh_dependencies: dict[str, frozenset[str]] = {}
        fresh_ranges: dict[str, tuple[int, int]] = {}
        declaration_to_block: dict[str, str] = {}

        # Re-send every block from the first affected one onwards so the environment
        # stays consistent. Unchanged blocks still reuse their stored conclusion even
        # though they are replayed on the server.
        for index in range(first_run, len(blocks)):
            block = blocks[index]
            request = Command(cmd=block.raw_text, env=env_id, declarations=True)
            response = self.server.run(request, verbose=self.verbose, add_to_session_cache=True)
            lean_requests += 1
            if isinstance(response, LeanError):
                raise RuntimeError(f"Lean REPL error: {response.message}")
            env_id = response.env
            self._checkpoints[block.block_id] = env_id

            names = [declaration.full_name for declaration in response.declarations]
            block_declarations[block.block_id] = response.declarations
            block_kinds[block.block_id] = BlockKind.DECLARATION if names else BlockKind.OTHER
            line_offset = block.start_line - 1
            for declaration in response.declarations:
                name = declaration.full_name
                declaration_to_block[name] = block.block_id
                status, diagnostics = self._status_for(declaration, response, line_offset=line_offset)
                fresh_results[name] = (status, diagnostics)
                fresh_dependencies[name] = self._declaration_dependencies(declaration)
                fresh_ranges[name] = (
                    declaration.range.start.line + line_offset,
                    declaration.range.finish.line + line_offset,
                )

        # Register untouched-prefix declarations from the store for report assembly.
        for index in range(0, first_run):
            block = blocks[index]
            names = stored_block_decl_names.get(block.block_id, [])
            block_kinds[block.block_id] = BlockKind.DECLARATION if names else BlockKind.OTHER
            for name in names:
                declaration_to_block[name] = block.block_id

        # Recompute dependency propagation with the fresh graph of this revision so
        # downstream declarations are classified correctly even if edges changed.
        dependencies_by_name.update(fresh_dependencies)
        defined_full_names = set(declaration_to_block)
        defined_short_names = {name.split(".")[-1]: name for name in defined_full_names}
        invalidated_names = set(seed_invalidated_names)
        for name in fresh_results:
            if declaration_to_block[name] in directly_changed_blocks:
                invalidated_names.add(name)
        frontier = list(invalidated_names)
        while frontier:
            changed = frontier.pop()
            changed_shorts = {changed, changed.split(".")[-1]}
            for name, deps in dependencies_by_name.items():
                if name not in declaration_to_block or name in invalidated_names:
                    continue
                if any(
                    (dep in changed_shorts and resolves_to_defined(dep) == changed) or dep == changed
                    for dep in deps
                ):
                    invalidated_names.add(name)
                    frontier.append(name)
        if changed_other_block_ids:
            other_indices = [
                index for index, block in enumerate(blocks) if block.block_id in changed_other_block_ids
            ]
            for index in range(min(other_indices), len(blocks)):
                for name, block_id in declaration_to_block.items():
                    if block_id == blocks[index].block_id:
                        invalidated_names.add(name)

        # ------------------------------------------------------------- assemble
        current_names_ordered: list[str] = []
        for block in blocks:
            fresh = block_declarations.get(block.block_id)
            if fresh:
                names = [d.full_name for d in fresh]
            else:
                names = stored_block_decl_names.get(block.block_id, [])
            current_names_ordered.extend(names)

        previous_names = set(previous.declarations) if previous is not None else set()
        report.removed_names = sorted(previous_names - set(current_names_ordered))
        report.reintroduced_names = sorted(
            {
                name
                for name in current_names_ordered
                if declaration_to_block[name] in reintroduced_block_ids
            }
        )

        new_store_declarations: dict[str, _StoredDeclaration] = {}

        for name in current_names_ordered:
            block_id = declaration_to_block[name]
            was_seen_before = previous is not None and name in previous.declarations
            is_freshly_checked = name in fresh_results and (
                force_full or not was_seen_before or name in invalidated_names
            )

            if is_freshly_checked:
                status, diagnostics = fresh_results[name]
                result = DeclarationResult(
                    name=name,
                    block_id=block_id,
                    status=status,
                    revision=revision,
                    checked=True,
                    reintroduced=block_id in reintroduced_block_ids,
                    diagnostics=diagnostics,
                    dependencies=fresh_dependencies[name],
                    start_line=fresh_ranges[name][0],
                    end_line=fresh_ranges[name][1],
                )
                report.checked_names.append(name)
            elif was_seen_before:
                stored = previous.declarations[name]  # type: ignore[union-attr]
                result = DeclarationResult(
                    name=name,
                    block_id=block_id,
                    status=CheckStatus(stored.status),
                    revision=revision,
                    checked=True,
                    reused_from=stored.revision,
                    reintroduced=block_id in reintroduced_block_ids,
                    diagnostics=[],
                    dependencies=frozenset(stored.dependencies),
                    start_line=stored.start_line,
                    end_line=stored.end_line,
                )
                report.reused_names.append(name)
            else:
                # Declaration known to exist but not freshly checked and not reusable.
                stored = previous.declarations.get(name) if previous is not None else None
                result = DeclarationResult(
                    name=name,
                    block_id=block_id,
                    status=CheckStatus(stored.status) if stored else CheckStatus.ERROR,
                    revision=revision,
                    checked=False,
                    dependencies=frozenset(stored.dependencies) if stored else frozenset(),
                    start_line=stored.start_line if stored else 0,
                    end_line=stored.end_line if stored else 0,
                )
                report.unchecked_names.append(name)

            report.declarations[name] = result
            new_store_declarations[name] = _StoredDeclaration(
                name=name,
                block_id=block_id,
                status=result.status.value,
                revision=revision,
                dependencies=sorted(result.dependencies),
                start_line=result.start_line,
                end_line=result.end_line,
                diagnostics=[asdict(diag) for diag in result.diagnostics],
            )

        report.lean_requests = lean_requests

        seen_block_ids = list(dict.fromkeys(
            [*(previous.seen_block_ids if previous is not None else []), *(b.block_id for b in blocks)]
        ))
        self._store[key] = _StoredRevision(
            revision=revision,
            source_hash=source_hash,
            block_ids=[block.block_id for block in blocks],
            block_kinds={block.block_id: block_kinds.get(block.block_id, BlockKind.OTHER).value for block in blocks},
            block_declarations={
                block.block_id: (
                    [d.full_name for d in block_declarations[block.block_id]]
                    if block_declarations.get(block.block_id)
                    else stored_block_decl_names.get(block.block_id, [])
                )
                for block in blocks
            },
            declarations=new_store_declarations,
            seen_block_ids=seen_block_ids,
        )
        self._save()
        return report


