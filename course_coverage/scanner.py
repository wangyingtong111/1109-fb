"""A small, dependency-free Coq document scanner.

The scanner turns a Coq source text into ordered *groups*: each group is
one top-level unit that the kernel either accepts or rejects as a whole
(a single command such as ``Require``/``Compute``/``Check``/``Module``,
or a proof-mode declaration spanning from ``Lemma``/``Theorem`` through
its closing ``Qed``/``Defined``).

The split is deliberately conservative and only relies on lexical facts
(nested ``(* ... *)`` comments, string literals, and the ``.`` command
terminator) plus a small set of vernacular keywords.  It is not a full
Coq parser; it is accurate for the course documents shipped with this
package and for the short fixtures used by the acceptance tests.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field
from typing import Optional


THEOREM_KEYWORDS = ("Lemma", "Theorem", "Proposition", "Corollary", "Remark", "Fact", "Example")
NAME_KEYWORDS = THEOREM_KEYWORDS + (
    "Definition",
    "Fixpoint",
    "CoFixpoint",
    "Inductive",
    "CoInductive",
    "Record",
    "Axiom",
    "Parameter",
    "Conjecture",
)
NAME_KINDS = frozenset(keyword.lower() for keyword in NAME_KEYWORDS)

_NAME_RE = re.compile(r"^(?P<kw>[A-Za-z_][A-Za-z0-9_]*)\s+(?:Type\s+)?(?P<name>[A-Za-z_][A-Za-z0-9_']*)")
_MODULE_RE = re.compile(r"^Module\s+(?:Type\s+|Class\s+)?([A-Za-z_][A-Za-z0-9_']*)")
_END_RE = re.compile(r"^End(?:\s+([A-Za-z_][A-Za-z0-9_']*))?")
_SECTION_END_RE = re.compile(r"^Section(?:\s+([A-Za-z_][A-Za-z0-9_']*))?")


@dataclass
class Sentence:
    """A dot-terminated lexical sentence."""

    index: int
    start_offset: int
    end_offset: int
    text: str
    cleaned: str
    start_line: int
    end_line: int


@dataclass
class CommandGroup:
    """A top-level declaration or command with its full source span."""

    index: int
    kind: str
    name: Optional[str]
    qualified_name: Optional[str]
    module: Optional[str]
    start_offset: int
    end_offset: int
    start_line: int
    end_line: int
    sentence_indices: list[int] = field(default_factory=list)
    expect_failure: bool = False
    term_mode: bool = False
    expression: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "kind": self.kind,
            "name": self.name,
            "qualified_name": self.qualified_name,
            "module": self.module,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "start_offset": self.start_offset,
            "end_offset": self.end_offset,
            "sentence_indices": list(self.sentence_indices),
            "expect_failure": self.expect_failure,
            "term_mode": self.term_mode,
            "expression": self.expression,
        }


@dataclass
class Document:
    source: str
    line_starts: list[int]
    sentences: list[Sentence]
    groups: list[CommandGroup]

    def line_of_offset(self, offset: int) -> int:
        return bisect.bisect_right(self.line_starts, max(0, min(offset, len(self.source))))

    def group_for_line(self, line: int) -> Optional[CommandGroup]:
        """Return the group whose source span contains ``line`` (1-based)."""
        for group in self.groups:
            if group.start_line <= line <= group.end_line:
                return group
        # Fall back to the last group starting at or before the line.
        candidates = [g for g in self.groups if g.start_line <= line]
        return candidates[-1] if candidates else None

    def find_declarations(self, query: str) -> list[CommandGroup]:
        """Resolve a bare name or a ``Module.name`` qualified query."""
        query = query.strip()
        if "." in query:
            exact = [g for g in self.groups if g.qualified_name == query]
            if exact:
                return exact
        bare = [g for g in self.groups if g.name == query and g.kind in NAME_KINDS]
        if bare:
            return bare
        # Tolerate queries written with the module path but matching the
        # final component when the qualified prefix differs only by case.
        suffix = query.split(".")[-1]
        return [g for g in self.groups if g.name == suffix and g.kind in NAME_KINDS]


def build_line_starts(text: str) -> list[int]:
    starts = [0]
    for index, char in enumerate(text):
        if char == "\n":
            starts.append(index + 1)
    return starts


def line_at_offset(line_starts: list[int], offset: int) -> int:
    return bisect.bisect_right(line_starts, max(0, offset))


def first_content_offset(text: str, start: int, end: int) -> int:
    """First offset in ``[start, end)`` that is not whitespace."""
    for offset in range(start, min(end, len(text))):
        if not text[offset].isspace():
            return offset
    return start


def _remove_comments(text: str) -> str:
    """Replace nested Coq comments with spaces, preserving offsets."""
    out = list(text)
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        if depth == 0 and text[i] == "(" and i + 1 < n and text[i + 1] == "*":
            depth = 1
            out[i] = " "
            out[i + 1] = " "
            i += 2
            continue
        if depth > 0:
            if text[i] == "(" and i + 1 < n and text[i + 1] == "*":
                depth += 1
                out[i] = out[i + 1] = " "
                i += 2
                continue
            if text[i] == "*" and i + 1 < n and text[i + 1] == ")":
                depth -= 1
                out[i] = out[i + 1] = " "
                i += 2
                continue
            if out[i] != "\n":
                out[i] = " "
            i += 1
            continue
        i += 1
    return "".join(out)


def split_sentences(text: str) -> list[tuple[int, int]]:
    """Return ``(start, end)`` offsets of dot-terminated sentences."""
    n = len(text)
    sentences: list[tuple[int, int]] = []
    start = 0
    i = 0
    in_string = False
    comment_depth = 0
    while i < n:
        char = text[i]
        if comment_depth > 0:
            if char == "(" and i + 1 < n and text[i + 1] == "*":
                comment_depth += 1
                i += 2
                continue
            if char == "*" and i + 1 < n and text[i + 1] == ")":
                comment_depth -= 1
                i += 2
                continue
            i += 1
            continue
        if in_string:
            if char == "\\" and i + 1 < n:
                i += 2
                continue
            if char == '"':
                if i + 1 < n and text[i + 1] == '"':
                    i += 2
                    continue
                in_string = False
            i += 1
            continue
        if char == '"':
            in_string = True
            i += 1
            continue
        if char == "(" and i + 1 < n and text[i + 1] == "*":
            comment_depth = 1
            i += 2
            continue
        if char == ".":
            next_char = text[i + 1] if i + 1 < n else ""
            if next_char == "" or next_char.isspace() or next_char == "(":
                end = i + 1
                sentences.append((start, end))
                i = end
                start = i
                continue
        i += 1
    tail = text[start:]
    if tail.strip():
        sentences.append((start, n))
    return sentences


def _clean_prefix(slice_text: str) -> str:
    no_comments = _remove_comments(slice_text)
    return re.sub(r"\s+", " ", no_comments).strip()


def _classify_sentence(sentence: Sentence) -> dict:
    """Classify one sentence. Returns a descriptor dict."""
    clean = sentence.cleaned
    expect_failure = False
    if clean.startswith("Fail") and (len(clean) == 4 or clean[4].isspace()):
        expect_failure = True
        clean = clean[4:].strip()

    if clean in ("Qed.", "Qed") or re.match(r"^Qed\b", clean):
        return {"kind": "qed", "name": None, "expect_failure": expect_failure}
    if re.match(r"^(Defined|Defined\.)\b", clean):
        return {"kind": "defined", "name": None, "expect_failure": expect_failure}

    module_match = _MODULE_RE.match(clean)
    if module_match and clean.startswith("Module"):
        return {"kind": "module", "name": module_match.group(1), "expect_failure": expect_failure}
    end_match = _END_RE.match(clean)
    if end_match and clean.startswith("End"):
        return {"kind": "module_end", "name": end_match.group(1), "expect_failure": expect_failure}
    if clean.startswith("Section"):
        match = _SECTION_END_RE.match(clean)
        return {"kind": "section", "name": match.group(1) if match else None,
                "expect_failure": expect_failure}
    if clean.startswith(("Require", "Import", "Export")):
        return {"kind": "import", "name": None, "expect_failure": expect_failure}
    if clean.startswith("Compute"):
        return {"kind": "compute", "name": None, "expression": clean[len("Compute"):].strip().rstrip("."),
                "expect_failure": expect_failure}
    eval_match = re.match(r"^Eval\s+(?:[A-Za-z_]+\s+)?(.*)$", clean)
    if clean.startswith("Eval") and eval_match:
        return {"kind": "compute", "name": None,
                "expression": eval_match.group(1).strip().rstrip("."),
                "expect_failure": expect_failure}
    if clean.startswith("Check"):
        return {"kind": "check", "name": None, "expect_failure": expect_failure}
    if clean.startswith(("Notation", "Hint", "Tactic", "Ltac", "Ltac2", "Opaque", "Transparent",
                         "Set", "Unset", "Open", "Close", "Declare", "Register", "From",
                         "Arguments", "Implicit", "Canonical", "Coercion", "Class", "Instance")):
        return {"kind": "vernacular", "name": None, "expect_failure": expect_failure}

    name_match = _NAME_RE.match(clean)
    if name_match and name_match.group("kw") in NAME_KEYWORDS:
        keyword = name_match.group("kw")
        name = name_match.group("name")
        term_mode = ":=" in clean
        return {
            "kind": keyword.lower(),
            "name": name,
            "term_mode": term_mode,
            "expect_failure": expect_failure,
        }
    return {"kind": "unknown", "name": None, "expect_failure": expect_failure}


def scan_document(source: str) -> Document:
    """Parse ``source`` into sentences and grouped top-level commands."""
    line_starts = build_line_starts(source)
    raw_sentences = split_sentences(source)
    sentences: list[Sentence] = []
    for index, (start, end) in enumerate(raw_sentences):
        slice_text = source[start:end]
        content_start = first_content_offset(source, start, end)
        sentences.append(
            Sentence(
                index=index,
                start_offset=start,
                end_offset=end,
                text=slice_text,
                cleaned=_clean_prefix(slice_text),
                start_line=line_at_offset(line_starts, content_start),
                end_line=line_at_offset(line_starts, max(start, end - 1)),
            )
        )

    descriptors = [_classify_sentence(sentence) for sentence in sentences]
    groups: list[CommandGroup] = []
    module_stack: list[str] = []
    group_index = 0
    i = 0
    while i < len(sentences):
        sentence = sentences[i]
        desc = descriptors[i]
        kind = desc["kind"]
        name = desc.get("name")

        if kind == "module":
            module_stack.append(name or "")
            qualified = name
            groups.append(_make_group(group_index, [i], sentence, kind, name, qualified,
                                     ".".join(module_stack[:-1]) or None, desc))
            group_index += 1
            i += 1
            continue

        if kind == "module_end":
            if module_stack:
                if not name or module_stack[-1] == name:
                    module_stack.pop()
                else:
                    module_stack.pop()
            groups.append(_make_group(group_index, [i], sentence, "module_end", name,
                                     name or "End", ".".join(module_stack) or None, desc))
            group_index += 1
            i += 1
            continue

        proof_mode = kind in {k.lower() for k in THEOREM_KEYWORDS} and not desc.get("term_mode")
        if proof_mode:
            end_i = i
            for j in range(i + 1, len(sentences)):
                if descriptors[j]["kind"] in ("qed", "defined"):
                    end_i = j
                    break
            last = sentences[end_i]
            qualified = ".".join(module_stack + [name]) if name else None
            group = CommandGroup(
                index=group_index,
                kind=kind,
                name=name,
                qualified_name=qualified,
                module=".".join(module_stack) or None,
                start_offset=sentence.start_offset,
                end_offset=last.end_offset,
                start_line=sentence.start_line,
                end_line=last.end_line,
                sentence_indices=list(range(i, end_i + 1)),
                expect_failure=bool(desc.get("expect_failure")),
                term_mode=False,
                expression=desc.get("expression"),
            )
            groups.append(group)
            group_index += 1
            i = end_i + 1
            continue

        qualified = None
        if name and kind in NAME_KINDS:
            qualified = ".".join(module_stack + [name]) if module_stack else name
        groups.append(_make_group(group_index, [i], sentence, kind, name, qualified,
                                 ".".join(module_stack) or None, desc))
        group_index += 1
        i += 1

    return Document(source=source, line_starts=line_starts, sentences=sentences, groups=groups)


def _make_group(index: int, sentence_indices: list[int], sentence: Sentence, kind: str,
                name: Optional[str], qualified_name: Optional[str], module: Optional[str],
                desc: dict) -> CommandGroup:
    return CommandGroup(
        index=index,
        kind=kind,
        name=name,
        qualified_name=qualified_name,
        module=module,
        start_offset=sentence.start_offset,
        end_offset=sentence.end_offset,
        start_line=sentence.start_line,
        end_line=sentence.end_line,
        sentence_indices=sentence_indices,
        expect_failure=bool(desc.get("expect_failure")),
        term_mode=bool(desc.get("term_mode")),
        expression=desc.get("expression"),
    )
