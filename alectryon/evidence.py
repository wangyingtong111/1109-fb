"""Verifiable execution evidence for printed Coq computations.

Alectryon already preserves every Coq message as ordinary output.  This module
adds an opt-in evidence layer for teaching documents in which a completed
existence proof supplies a witness and later ``Compute`` commands print values
derived from that witness.

The evidence protocol is deliberately annotation-based:

.. code-block:: coq

   (* alectryon-evidence: id=witness_value proof=witness_has_even witness=witness *)
   Compute match witness with Some n => n | None => 0 end.

A record is confirmed only when all of the following hold in the same recorder
run:

* the marked sentence is a real ``Compute``/``Eval`` command executed by an
  Alectryon Coq driver;
* Coq returned a parseable computation message;
* the named proof has a successful ``Qed``/``Defined`` (not ``Admitted`` or an
  incomplete proof); and
* the proof declaration and computation both mention the declared witness.

Plain ``idtac`` output, including text identical to a computed result, remains
in ``ordinary_messages`` but can never become a confirmed witness by textual
similarity alone.

Reports are ordinary JSON files.  ``query_witness`` and
:class:`EvidenceReport` only read a report; they never start Coq or rerun a
downstream proof.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Union

from . import __version__, core

SCHEMA_VERSION = "alectryon.evidence.report/v1"
DIRECTIVE_PROTOCOL = "alectryon-evidence/1"

DEFAULT_MAX_LIST_ITEMS = 64
DEFAULT_MAX_OUTPUT_CHARS = 12_000

DIRECTIVE_RE = re.compile(
    r"\(\*\s*alectryon-evidence\s*:\s*(?P<body>.*?)\s*\*\)",
    re.DOTALL,
)
COMPUTE_COMMAND_RE = re.compile(
    r"^\s*(?:Compute\b|Eval\b(?:\s+(?:cbv|cbn|lazy|vm_compute|native_compute|simpl|red|hnf)\b)?(?:\s+in\b|\s+.*\bin\b))",
    re.IGNORECASE,
)
PROOF_START_RE = re.compile(
    r"^\s*(?P<kind>Lemma|Theorem|Fact|Remark|Corollary|Proposition|Example)\s+"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_'.]*)",
    re.IGNORECASE,
)
PROOF_CLOSE_RE = re.compile(r"^\s*(?P<command>Qed|Defined|Admitted)\b", re.IGNORECASE)
RESULT_MULTILINE_RE = re.compile(
    r"(?:^|\n)\s*=\s*(?P<value>.*?)\n\s*:\s*(?P<type>[^\n]+?)\s*$",
    re.DOTALL,
)
RESULT_ONELINE_RE = re.compile(
    r"^\s*=\s*(?P<value>.*?)\s*:\s*(?P<type>[A-Za-z0-9_.' ]+)\s*$",
    re.DOTALL,
)
ERROR_TEXT_RE = re.compile(
    r"error|incomplete proof|attempt to save|uncaught exception|Coq raised",
    re.IGNORECASE,
)

PathLike = Union[str, os.PathLike[str]]
ReportInput = Union[Dict[str, Any], PathLike]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_json(value: Any) -> str:
    return sha256_text(json.dumps(value, ensure_ascii=False, sort_keys=True))


def write_json_report(path: PathLike, report: Dict[str, Any]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    return path


def load_json_report(path: PathLike) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def line_col(source: str, offset: int) -> Dict[str, int]:
    line = source.count("\n", 0, max(0, offset)) + 1
    last_newline = source.rfind("\n", 0, max(0, offset))
    column = offset - last_newline
    return {"line": line, "column": column}


def parse_directive_attributes(body: str) -> Dict[str, str]:
    """Parse ``key=value`` pairs from an evidence directive comment."""
    attributes: Dict[str, str] = {}
    for token in shlex.split(body.replace(";", " "), comments=False, posix=True):
        if "=" not in token:
            continue
        key, value = token.split("=", 1)
        attributes[key.strip()] = value.strip().strip("\"'")
    return attributes


class CoqValueParser:
    """A small parser for the JSON-like values printed by ``Compute``."""

    def __init__(self, text: str):
        self.text = text
        self.pos = 0
        self.length = len(text)

    def skip_whitespace(self) -> None:
        while self.pos < self.length and self.text[self.pos].isspace():
            self.pos += 1

    def parse(self) -> Any:
        value = self.parse_value()
        self.skip_whitespace()
        return value

    def parse_value(self) -> Any:
        self.skip_whitespace()
        if self.pos >= self.length:
            raise ValueError("empty Coq value")
        char = self.text[self.pos]
        if char == '"':
            return self.parse_string()
        if char == "[":
            return self.parse_list()
        if char == "(":
            return self.parse_tuple()
        if char.isdigit() or (char == "-" and self.pos + 1 < self.length
                              and self.text[self.pos + 1].isdigit()):
            return self.parse_number()
        if char.isalpha() or char == "_":
            return self.parse_identifier_or_application()
        raise ValueError(f"unexpected Coq token at {self.pos}: {char!r}")

    def parse_string(self) -> str:
        assert self.text[self.pos] == '"'
        self.pos += 1
        result: List[str] = []
        escapes = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\",
                   "'": "'", "0": "\0"}
        while self.pos < self.length:
            char = self.text[self.pos]
            if char == '"':
                self.pos += 1
                return "".join(result)
            if char != "\\":
                result.append(char)
                self.pos += 1
                continue
            self.pos += 1
            if self.pos >= self.length:
                break
            escape = self.text[self.pos]
            if escape in escapes:
                result.append(escapes[escape])
                self.pos += 1
            elif escape.isdigit():
                digits = ""
                for _ in range(3):
                    if self.pos < self.length and self.text[self.pos].isdigit():
                        digits += self.text[self.pos]
                        self.pos += 1
                    else:
                        break
                result.append(chr(int(digits or "0", 8)))
            elif escape == "x":
                self.pos += 1
                hex_digits = ""
                for _ in range(2):
                    if self.pos < self.length and self.text[self.pos] in "0123456789abcdefABCDEF":
                        hex_digits += self.text[self.pos]
                        self.pos += 1
                    else:
                        break
                result.append(chr(int(hex_digits or "0", 16)))
            else:
                result.append(escape)
                self.pos += 1
        raise ValueError("unterminated Coq string")

    def parse_number(self) -> int:
        start = self.pos
        if self.text[self.pos] == "-":
            self.pos += 1
        while self.pos < self.length and self.text[self.pos].isdigit():
            self.pos += 1
        return int(self.text[start:self.pos])

    def parse_list(self) -> List[Any]:
        self.pos += 1  # [
        values: List[Any] = []
        while True:
            self.skip_whitespace()
            if self.pos < self.length and self.text[self.pos] == "]":
                self.pos += 1
                return values
            values.append(self.parse_value())
            self.skip_whitespace()
            if self.pos < self.length and self.text[self.pos] == ";":
                self.pos += 1
                continue
            if self.pos < self.length and self.text[self.pos] == "]":
                self.pos += 1
                return values
            raise ValueError("malformed Coq list")

    def parse_tuple(self) -> List[Any]:
        self.pos += 1  # (
        values: List[Any] = []
        while True:
            self.skip_whitespace()
            if self.pos < self.length and self.text[self.pos] == ")":
                self.pos += 1
                return values
            values.append(self.parse_value())
            self.skip_whitespace()
            if self.pos < self.length and self.text[self.pos] == ",":
                self.pos += 1
                continue
            if self.pos < self.length and self.text[self.pos] == ")":
                self.pos += 1
                return values
            raise ValueError("malformed Coq tuple")

    def parse_identifier_or_application(self) -> Any:
        start = self.pos
        while self.pos < self.length and (
                self.text[self.pos].isalnum() or self.text[self.pos] in "_.'"):
            self.pos += 1
        identifier = self.text[start:self.pos]
        if identifier == "true":
            return True
        if identifier == "false":
            return False
        if identifier == "None":
            return None
        saved = self.pos
        self.skip_whitespace()
        if self.pos >= self.length or self.text[self.pos] in "])[],;":
            self.pos = saved
            return identifier
        argument = self.parse_value()
        return {"constructor": identifier, "value": argument}


def parse_coq_value(text: str) -> Tuple[Any, bool, Optional[str]]:
    try:
        return CoqValueParser(text).parse(), True, None
    except (ValueError, IndexError) as exc:
        return None, False, str(exc)


def extract_compute_result(messages: Sequence[str]) -> Optional[Dict[str, Any]]:
    for message in messages:
        text = str(message).replace("\r\n", "\n").replace("\r", "\n")
        match = RESULT_MULTILINE_RE.search(text) or RESULT_ONELINE_RE.search(text)
        if match:
            value_text = match.group("value").strip("\n")
            return {
                "raw": text,
                "value_text": value_text,
                "coq_type": match.group("type").strip(),
                "matched": True,
            }
    if messages:
        text = str(messages[-1]).replace("\r\n", "\n").replace("\r", "\n")
        return {"raw": text, "value_text": text.strip(), "coq_type": None,
                "matched": False}
    return None


class EvidenceObserver(core.Observer):
    """Collect Alectryon observer notifications while retaining stderr output."""

    def __init__(self, echo: bool = True):
        super().__init__()
        self.echo = echo
        self.notifications: List[Dict[str, Any]] = []
        self.driver: Optional[core.Driver] = None

    def attach_driver(self, driver: core.Driver) -> None:
        self.driver = driver

    def _notify(self, notification: core.Notification) -> None:
        location = notification.location.as_header() if notification.location else None
        self.notifications.append({
            "level": notification.level,
            "message": notification.message,
            "location": location,
        })
        if self.echo:
            sys.stderr.write(notification.as_text() + "\n")


def _event_from_fragment(fragment: Any, chunk_index: int, fragment_index: int,
                         cursor: int) -> Optional[Dict[str, Any]]:
    kind = None
    contents = ""
    messages: List[str] = []
    goals = 0

    if isinstance(fragment, core.RichSentence):
        kind = "sentence"
        contents = fragment.input.contents if fragment.input is not None else ""
        for output in fragment.outputs:
            if isinstance(output, core.Messages):
                messages.extend(message.contents for message in output.messages)
            elif isinstance(output, core.Goals):
                goals += len(output.goals)
    elif isinstance(fragment, core.Sentence):
        kind = "sentence"
        contents = fragment.contents
        messages = [message.contents for message in fragment.messages]
        goals = len(fragment.goals)
    elif isinstance(fragment, core.Text):
        kind = "text"
        contents = fragment.contents
    elif isinstance(fragment, dict):
        fragment_type = fragment.get("_type")
        if fragment_type == "sentence":
            kind = "sentence"
            contents = str(fragment.get("contents", ""))
            for message in fragment.get("messages", []):
                if isinstance(message, dict):
                    messages.append(str(message.get("contents", "")))
                else:
                    messages.append(str(message))
            goals = len(fragment.get("goals", []))
        elif fragment_type == "text":
            kind = "text"
            contents = str(fragment.get("contents", ""))
        elif "contents" in fragment and isinstance(fragment["contents"], str):
            kind = "text"
            contents = fragment["contents"]
    elif isinstance(fragment, str):
        kind = "text"
        contents = fragment

    if kind is None:
        return None
    return {
        "chunk": chunk_index,
        "fragment_index": fragment_index,
        "kind": kind,
        "contents": contents,
        "messages": messages,
        "goals": goals,
        "start": cursor,
        "end": cursor + len(contents),
    }


def normalize_events(annotated: Any) -> List[Dict[str, Any]]:
    """Normalize live fragments or decoded Alectryon JSON into event records."""
    if isinstance(annotated, dict):
        chunks: List[Any] = [annotated]
    elif annotated and isinstance(annotated[0], (list, tuple)):
        chunks = list(annotated)
    else:
        chunks = [annotated]

    events: List[Dict[str, Any]] = []
    for chunk_index, chunk in enumerate(chunks):
        cursor = 0
        for fragment_index, fragment in enumerate(chunk or []):
            event = _event_from_fragment(
                fragment, chunk_index, fragment_index, cursor)
            if event is None:
                continue
            event["global_index"] = len(events)
            events.append(event)
            cursor = event["end"]
    return events


def _extract_proofs(events: Sequence[Dict[str, Any]],
                     diagnostics: Sequence[Dict[str, Any]],
                     source: str) -> List[Dict[str, Any]]:
    proofs: List[Dict[str, Any]] = []
    open_proof: Optional[Dict[str, Any]] = None

    for event in events:
        if event["kind"] != "sentence":
            continue
        command = event["contents"].strip()
        start_match = PROOF_START_RE.match(command)
        if start_match:
            proof = {
                "name": start_match.group("name"),
                "kind": start_match.group("kind").capitalize(),
                "declaration": command,
                "sentence_index": event["global_index"],
                **line_col(source, event["start"]),
                "status": "open",
                "closer": None,
                "close_sentence_index": None,
                "error": None,
            }
            proofs.append(proof)
            open_proof = proof
            continue

        close_match = PROOF_CLOSE_RE.match(command)
        if close_match and open_proof is not None:
            closer = close_match.group("command").capitalize()
            open_proof["closer"] = closer
            open_proof["close_sentence_index"] = event["global_index"]
            location = line_col(source, event["start"])
            open_proof["line"] = location["line"]
            open_proof["column"] = location["column"]
            error_messages = [
                message for message in event["messages"]
                if ERROR_TEXT_RE.search(message)
            ]
            diagnostic_errors = [
                item["message"] for item in diagnostics
                if item.get("level", 0) >= 3
                and open_proof["name"] in item.get("message", "")
            ]
            if closer == "Admitted":
                open_proof["status"] = "admitted"
                open_proof["error"] = "Proof was closed with Admitted; it is not a completed kernel check."
            elif error_messages or diagnostic_errors:
                open_proof["status"] = "failed"
                open_proof["error"] = (error_messages or diagnostic_errors)[0].strip()
            else:
                open_proof["status"] = "closed"
            open_proof = None

    for proof in proofs:
        if proof["status"] == "open":
            proof["error"] = "Proof has no Qed/Defined/Admitted closer in this run."
        elif proof["status"] == "closed":
            diagnostic_errors = [
                item["message"] for item in diagnostics
                if item.get("level", 0) >= 3 and proof["name"] in item.get("message", "")
            ]
            if diagnostic_errors:
                proof["status"] = "failed"
                proof["error"] = diagnostic_errors[0].strip()
    return proofs


def _find_directives(events: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    directives: List[Dict[str, Any]] = []
    for event in events:
        if event["kind"] != "text":
            continue
        for match in DIRECTIVE_RE.finditer(event["contents"]):
            target = None
            for later in events[event["global_index"] + 1:]:
                if later["chunk"] != event["chunk"]:
                    break
                if later["kind"] == "sentence":
                    target = later
                    break
            directives.append({
                "attributes": parse_directive_attributes(match.group("body")),
                "raw": match.group(0),
                "text_event_index": event["global_index"],
                "match_start": event["start"] + match.start(),
                "match_end": event["start"] + match.end(),
                "target": target,
            })
    return directives


def _limit_value(value: Any, limit: Optional[int]) -> Tuple[Any, List[Dict[str, Any]]]:
    truncations: List[Dict[str, Any]] = []
    stored = value
    if isinstance(value, list) and limit is not None and len(value) > limit:
        truncations.append({
            "type": "list_items",
            "limit": limit,
            "total_items": len(value),
            "visible_items": limit,
            "omitted_items": len(value) - limit,
            "missing_after_index": limit,
        })
        stored = value[:limit]
    return stored, truncations


def mentions_anchor(name: str, text: str) -> bool:
    """Word-boundary test for a Coq identifier in source or rendered text."""
    if not name:
        return False
    return bool(re.search(
        r"(?<![A-Za-z0-9_'])" + re.escape(name) + r"(?![A-Za-z0-9_'])", text))


DEFINITION_RE = re.compile(
    r"^\s*(?:Definition|Fixpoint|CoFixpoint|Let|Example)\s+"
    r"(?:\([^)]*\)\s*)?"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_'.]*)",
    re.IGNORECASE)
PROOF_WITNESS_RE = re.compile(
    r"(?P<lhs>[A-Za-z_][A-Za-z0-9_'.]*)\s*=\s*Some\b"
    r"|Some\s+[A-Za-z_][A-Za-z0-9_'.]*\s*=\s*(?P<rhs>[A-Za-z_][A-Za-z0-9_'.]*)")


def _extract_definitions(events: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Names of locally defined constants (``Definition``/``Fixpoint``/...)."""
    definitions: List[Dict[str, Any]] = []
    for event in events:
        if event["kind"] != "sentence":
            continue
        match = DEFINITION_RE.match(event["contents"].strip())
        if not match:
            continue
        name = match.group("name")
        if name in ("Lemma", "Theorem", "Fact", "Remark", "Corollary",
                    "Proposition"):
            continue
        definitions.append({
            "name": name,
            "sentence_index": event["global_index"],
            "start": event["start"],
            "end": event["end"],
        })
    return definitions


def _proof_witness_names(proof: Dict[str, Any]) -> List[str]:
    """Recover the witness constant from an existential proof statement.

    A lesson of the form ``exists n, witness = Some n /\\ ...`` makes the
    equation ``witness = Some n`` the anchor that ties the proof to the
    computed witness.
    """
    names: List[str] = []
    for match in PROOF_WITNESS_RE.finditer(proof.get("declaration", "")):
        name = match.group("lhs") or match.group("rhs")
        if name and name not in names:
            names.append(name)
    return names


def _discover_auto_directives(
        events: Sequence[Dict[str, Any]],
        proofs: Sequence[Dict[str, Any]],
        definitions: Sequence[Dict[str, Any]],
        explicit_target_indices: Set[int]) -> List[Dict[str, Any]]:
    """Synthesize evidence directives for unmarked Compute sentences.

    The explicit directive protocol is optional.  When an author (or a
    verifier-supplied lesson) only writes ordinary ``Compute`` commands, the
    recorder still links each real computation to the nearest preceding
    completed existential proof that shares the computed witness anchor.
    Unfinished or missing proofs simply leave the item unconfirmed.
    """
    definition_names = [item["name"] for item in definitions]
    auto_directives: List[Dict[str, Any]] = []

    for event in events:
        if event["kind"] != "sentence":
            continue
        target_index = event["global_index"]
        if target_index in explicit_target_indices:
            continue
        command = event["contents"]
        if not COMPUTE_COMMAND_RE.match(command.strip()):
            continue

        command_anchors = [
            name for name in definition_names if mentions_anchor(name, command)
        ]
        closed_proofs = [
            proof for proof in proofs
            if proof.get("status") == "closed"
            and (proof.get("close_sentence_index") is None
                 or proof["close_sentence_index"] <= target_index)
        ]

        chosen: Optional[Dict[str, Any]] = None
        chosen_shared: List[str] = []
        chosen_witness_hint: Optional[str] = None
        best_score = -1
        for proof in closed_proofs:
            declaration = proof.get("declaration", "")
            shared = [name for name in command_anchors
                      if mentions_anchor(name, declaration)]
            witness_hints = _proof_witness_names(proof)
            hint_in_command = [name for name in witness_hints
                               if mentions_anchor(name, command)]
            score = len(shared) + 2 * len(hint_in_command)
            if any("witness" in name.lower() for name in shared + hint_in_command):
                score += 1
            recency = proof.get("close_sentence_index",
                                proof.get("sentence_index", 0)) or 0
            if score > best_score or (
                    score == best_score and chosen is not None
                    and recency > (chosen.get("close_sentence_index") or 0)):
                best_score = score
                chosen = proof
                chosen_shared = shared
                chosen_witness_hint = (
                    next((name for name in witness_hints
                          if mentions_anchor(name, declaration)), None)
                    or (witness_hints[0] if witness_hints else None))

        witness_name = chosen_witness_hint
        if witness_name is None and chosen_shared:
            witness_name = chosen_shared[0]
        if witness_name is None and command_anchors:
            witness_name = command_anchors[0]

        dependency_names = [
            name for name in command_anchors if name != witness_name
        ]
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", witness_name or "compute")[:40]
        attributes: Dict[str, str] = {
            "id": f"auto_{target_index}_{slug}",
            "auto": "true",
        }
        if chosen is not None:
            attributes["proof"] = chosen["name"]
        if witness_name:
            attributes["witness"] = witness_name
        if dependency_names:
            attributes["depends"] = ",".join(dependency_names)

        auto_directives.append({
            "attributes": attributes,
            "raw": None,
            "text_event_index": target_index,
            "match_start": None,
            "match_end": None,
            "target": event,
            "automatic": True,
            "shared_anchors": chosen_shared,
        })
    return auto_directives


def _build_item(directive: Dict[str, Any], proofs_by_name: Dict[str, Dict[str, Any]],
                run_id: str, source_path: str, source: str,
                max_list_items: Optional[int], max_output_chars: Optional[int]) -> Dict[str, Any]:
    attributes = directive["attributes"]
    target = directive["target"]
    evidence_id = attributes.get("id") or f"evidence_sentence_{target['global_index'] if target else 'missing'}"
    proof_name = attributes.get("proof")
    witness_name = attributes.get("witness")
    dependency_names = [
        name.strip() for name in attributes.get("depends", "").split(",") if name.strip()
    ]
    anchor_names = list(dict.fromkeys(
        ([witness_name] if witness_name else []) + dependency_names))

    command = target["contents"] if target is not None else ""
    is_compute = bool(COMPUTE_COMMAND_RE.match(command))
    result = extract_compute_result(target["messages"]) if target is not None else None

    parsed_value: Any = None
    parsed = False
    parse_error: Optional[str] = None
    if result and result.get("matched"):
        parsed_value, parsed, parse_error = parse_coq_value(result["value_text"])

    value, value_truncations = _limit_value(parsed_value, max_list_items)

    raw_output = result["raw"] if result else "\n".join(target["messages"] if target else [])
    raw_total_chars = len(raw_output)
    raw_truncated = False
    if max_output_chars is not None and len(raw_output) > max_output_chars:
        raw_output = raw_output[:max_output_chars]
        raw_truncated = True
        value_truncations.append({
            "type": "output_chars",
            "limit": max_output_chars,
            "total_chars": raw_total_chars,
            "omitted_chars": raw_total_chars - max_output_chars,
            "missing_after_char": max_output_chars,
        })

    proof = proofs_by_name.get(proof_name) if proof_name else None
    command_anchors = [name for name in anchor_names if mentions_anchor(name, command)]
    proof_anchors = [
        name for name in anchor_names
        if proof is not None and mentions_anchor(name, proof["declaration"])
    ]
    command_mentions_witness = bool(witness_name and mentions_anchor(witness_name, command))
    proof_mentions_witness = bool(
        witness_name and proof is not None and mentions_anchor(witness_name, proof["declaration"]))
    link_checks = {
        "proof_directive_present": bool(proof_name),
        "proof_exists": proof is not None,
        "proof_closed": bool(proof and proof["status"] == "closed"),
        "anchor_names": anchor_names,
        "computation_anchors": command_anchors,
        "proof_anchors": proof_anchors,
        "computation_mentions_witness": command_mentions_witness,
        "proof_mentions_witness": proof_mentions_witness,
    }

    if not is_compute:
        status = "rejected_command"
        reason = "marked sentence is not a Compute/Eval computation command"
    elif result is None or not result.get("matched"):
        status = "missing_output"
        reason = "Coq did not return a parseable Compute result"
    elif not proof_name:
        if directive.get("automatic"):
            status = "proof_not_linked"
            reason = ("no completed existential proof sharing the computation's "
                      "witness anchor was found before this command")
        else:
            status = "missing_proof_directive"
            reason = "directive does not name the proof supplying the witness"
    elif proof is None:
        status = "proof_not_found"
        reason = f"no proof named {proof_name!r} was executed in this run"
    elif proof["status"] != "closed":
        status = "proof_not_closed"
        reason = f"linked proof status is {proof['status']!r}"
    elif anchor_names and not (command_anchors and proof_anchors):
        status = "link_mismatch"
        reason = "computation and proof do not share a declared witness/dependency anchor"
    else:
        status = "confirmed"
        reason = "computation output and completed witness proof were observed in this run"

    truncated = bool(value_truncations)
    if status == "confirmed" and not truncated and parsed:
        evidence_state = "complete"
    elif truncated:
        evidence_state = "truncated"
    else:
        evidence_state = "incomplete"

    automatic = bool(directive.get("automatic"))
    directive_location = (
        line_col(source, directive["match_start"])
        if directive.get("match_start") is not None else None)
    target_location = line_col(source, target["start"]) if target else None
    item: Dict[str, Any] = {
        "id": evidence_id,
        "label": attributes.get("label"),
        "automatic": automatic,
        "confirmation_status": status,
        "confirmation_reason": reason,
        "confirmed": status == "confirmed",
        "evidence_state": evidence_state,
        "executed": target is not None,
        "output_captured": result is not None,
        "source": {
            "path": source_path,
            "chunk": target["chunk"] if target else directive.get("text_event_index"),
            "directive_line": directive_location["line"] if directive_location else None,
            "directive_column": directive_location["column"] if directive_location else None,
            "directive": directive.get("raw") or (
                "<auto-discovery>" if automatic else None),
            "sentence_index": target["global_index"] if target else None,
            "line": target_location["line"] if target_location else None,
            "column": target_location["column"] if target_location else None,
            "command": command,
        },
        "witness": witness_name,
        "proof_id": proof_name,
        "proof": proof,
        "link_checks": link_checks,
        "computation": {
            "kind": "compute" if is_compute else "other",
            "coq_type": result.get("coq_type") if result else None,
            "parsed": parsed,
            "parse_error": parse_error,
        },
        "value": value,
        "raw_output": raw_output,
        "raw_output_truncated": raw_truncated,
        "truncation": value_truncations,
        "provenance": {
            "schema": DIRECTIVE_PROTOCOL,
            "mode": "auto" if automatic else "directive",
            "run_id": run_id,
            "source_sha256": sha256_text(source),
        },
    }
    return item


def build_report(source: str, annotated: Any, *, source_path: PathLike = "<coq>",
                 driver_name: str = "sertop", driver_info: Optional[Dict[str, Any]] = None,
                 observer: Optional[EvidenceObserver] = None,
                 max_list_items: Optional[int] = DEFAULT_MAX_LIST_ITEMS,
                 max_output_chars: Optional[int] = DEFAULT_MAX_OUTPUT_CHARS,
                 run_id: Optional[str] = None, created_at: Optional[str] = None,
                 historical: Optional[Sequence[ReportInput]] = None,
                 auto_discover: bool = True) -> Dict[str, Any]:
    """Build a JSON-serializable evidence report from Alectryon fragments."""
    source_path = str(source_path)
    run_id = run_id or uuid.uuid4().hex
    events = normalize_events(annotated)
    diagnostics = list(observer.notifications if observer else [])
    proofs = _extract_proofs(events, diagnostics, source)
    proofs_by_name = {proof["name"]: proof for proof in proofs}
    directives = _find_directives(events)
    explicit_target_indices = {
        directive["target"]["global_index"]
        for directive in directives if directive.get("target") is not None
    }
    definitions = _extract_definitions(events)
    if auto_discover:
        directives = [
            *directives,
            *_discover_auto_directives(
                events, proofs, definitions, explicit_target_indices),
        ]

    items = [
        _build_item(directive, proofs_by_name, run_id, source_path, source,
                    max_list_items, max_output_chars)
        for directive in directives
    ]
    auto_item_count = sum(bool(item.get("automatic")) for item in items)

    target_to_evidence = {
        item["source"]["sentence_index"]: item["id"]
        for item in items if item["source"]["sentence_index"] is not None
    }
    ordinary_messages: List[Dict[str, Any]] = []
    for event in events:
        if event["kind"] != "sentence":
            continue
        location = line_col(source, event["start"])
        for message_index, message in enumerate(event["messages"]):
            ordinary_messages.append({
                "sentence_index": event["global_index"],
                "line": location["line"],
                "column": location["column"],
                "command": event["contents"].strip(),
                "message_index": message_index,
                "contents": message,
                "evidence_id": target_to_evidence.get(event["global_index"]),
            })

    confirmed_witnesses: Dict[str, Any] = {}
    duplicate_ids: List[str] = []
    for item in items:
        if not item["confirmed"]:
            continue
        if item["id"] in confirmed_witnesses:
            duplicate_ids.append(item["id"])
            continue
        confirmed_witnesses[item["id"]] = {
            "id": item["id"],
            "witness": item["witness"],
            "value": item["value"],
            "coq_type": item["computation"]["coq_type"],
            "complete": item["evidence_state"] == "complete",
            "truncated": bool(item["truncation"]),
            "truncation": item["truncation"],
            "proof": item["proof_id"],
            "proof_status": item["proof"]["status"] if item["proof"] else None,
            "run_id": run_id,
            "source_sentence_index": item["source"]["sentence_index"],
            "source_line": item["source"]["line"],
        }

    truncation_summary = {
        "truncated": any(bool(item["truncation"]) for item in items),
        "evidence_items_truncated": sum(bool(item["truncation"]) for item in items),
        "list_items_limited": sum(
            any(t["type"] == "list_items" for t in item["truncation"]) for item in items),
        "output_chars_limited": sum(item["raw_output_truncated"] for item in items),
        "missing_evidence": [
            {"evidence_id": item["id"], "status": item["confirmation_status"],
             "reason": item["confirmation_reason"],
             "truncation": item["truncation"]}
            for item in items
            if not item["confirmed"] or item["evidence_state"] != "complete"
        ],
    }

    max_level = max((item.get("level", 0) for item in diagnostics), default=0)
    if observer is not None:
        max_level = max(max_level, observer.exit_code)
    if max_level >= 3 or any(proof["status"] == "failed" for proof in proofs):
        status = "completed_with_errors"
    elif any(item["confirmation_status"] != "confirmed" for item in items) or \
            any(proof["status"] != "closed" for proof in proofs):
        status = "incomplete_evidence"
    else:
        status = "ok"

    driver = dict(driver_info or {})
    driver.setdefault("name", driver_name)
    report: Dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "run": {
            "run_id": run_id,
            "schema_version": SCHEMA_VERSION,
            "directive_protocol": DIRECTIVE_PROTOCOL,
            "created_at": created_at or utc_now_iso(),
            "generator": "Alectryon evidence recorder",
            "alectryon_version": __version__,
            "source_path": source_path,
            "source_sha256": sha256_text(source),
            "source_characters": len(source),
            "driver": driver,
            "options": {
                "max_list_items": max_list_items,
                "max_output_chars": max_output_chars,
                "auto_discover": auto_discover,
            },
            "python_version": sys.version.split()[0],
            "platform": platform.platform(),
        },
        "current_run_id": run_id,
        "status": status,
        "proofs": proofs,
        "evidence_items": items,
        "auto_evidence_item_count": auto_item_count,
        "confirmed_witnesses": confirmed_witnesses,
        "ordinary_messages": ordinary_messages,
        "truncation_summary": truncation_summary,
        "diagnostics": diagnostics,
        "duplicate_evidence_ids": duplicate_ids,
        "historical_runs": [],
        "lineage": {"current_run_id": run_id, "historical_run_ids": []},
    }
    if historical:
        attach_historical_reports(report, historical)
    return report


def normalize_historical(entry: ReportInput) -> Dict[str, Any]:
    if isinstance(entry, (str, Path)):
        data = load_json_report(entry)
        source = str(entry)
    else:
        data = entry
        source = "<in-memory>"

    if isinstance(data, dict) and data.get("schema") == SCHEMA_VERSION:
        run = data.get("run", {})
        return {
            "kind": "evidence_report",
            "source": source,
            "run_id": run.get("run_id"),
            "created_at": run.get("created_at"),
            "source_path": run.get("source_path"),
            "confirmed_witnesses": data.get("confirmed_witnesses", {}),
            "evidence_items": [
                {
                    "id": item.get("id"),
                    "confirmed": item.get("confirmed"),
                    "confirmation_status": item.get("confirmation_status"),
                    "value": item.get("value"),
                    "proof_id": item.get("proof_id"),
                    "truncation": item.get("truncation"),
                    "run_id": item.get("provenance", {}).get("run_id"),
                }
                for item in data.get("evidence_items", [])
            ],
        }
    if isinstance(data, list):
        events = normalize_events(data)
        messages = [
            {"sentence_index": event["global_index"],
             "command": event["contents"].strip(),
             "contents": message}
            for event in events if event["kind"] == "sentence"
            for message in event["messages"]
        ]
        return {
            "kind": "alectryon_json_print",
            "source": source,
            "import_id": "import-" + sha256_json(data)[:16],
            "message_count": len(messages),
            "messages": messages,
        }
    return {"kind": "unrecognized_record", "source": source, "data": data}


def attach_historical_reports(report: Dict[str, Any],
                              historical: Sequence[ReportInput]) -> Dict[str, Any]:
    normalized = [normalize_historical(entry) for entry in historical]
    report["historical_runs"] = normalized
    report["lineage"]["historical_run_ids"] = [
        item.get("run_id") or item.get("import_id") or item.get("source")
        for item in normalized
    ]
    return report


class EvidenceReport:
    """Read-only Python facade for an evidence report JSON document."""

    def __init__(self, data: Dict[str, Any]):
        self.data = data

    @classmethod
    def load(cls, path: PathLike) -> "EvidenceReport":
        return cls(load_json_report(path))

    @property
    def run_id(self) -> str:
        return str(self.data.get("current_run_id") or self.data["run"]["run_id"])

    @property
    def confirmed_witnesses(self) -> Dict[str, Any]:
        return self.data.get("confirmed_witnesses", {})

    def query(self, key: str, *, run_id: Optional[str] = None,
              include_historical: bool = False) -> List[Dict[str, Any]]:
        return query_witness(self.data, key, run_id=run_id,
                             include_historical=include_historical)

    def get(self, key: str) -> Optional[Any]:
        matches = self.query(key)
        return matches[0]["value"] if matches else None


def query_witness(report: Dict[str, Any], key: str, *,
                  run_id: Optional[str] = None,
                  include_historical: bool = False) -> List[Dict[str, Any]]:
    """Return confirmed witness records for ``key`` (evidence id or witness).

    Queries are pure and never execute Coq.  By default only the report's own
    current run is searched.  Old runs embedded in ``historical_runs`` are only
    returned when explicitly requested with ``include_historical=True``.
    """
    current_id = str(report.get("current_run_id") or report["run"]["run_id"])
    requested_run = run_id or current_id
    results: List[Dict[str, Any]] = []

    if requested_run == current_id:
        for item in report.get("evidence_items", []):
            if not item.get("confirmed"):
                continue
            if key not in (item.get("id"), item.get("witness")):
                continue
            results.append({
                "origin": "current_run",
                "run_id": current_id,
                "evidence_id": item["id"],
                "witness": item.get("witness"),
                "value": item.get("value"),
                "complete": item.get("evidence_state") == "complete",
                "truncation": item.get("truncation", []),
                "proof": item.get("proof_id"),
                "source_line": item["source"].get("line"),
            })
        return results

    if include_historical:
        for historical in report.get("historical_runs", []):
            historical_id = historical.get("run_id") or historical.get("import_id")
            if run_id is not None and historical_id != run_id:
                continue
            if historical.get("kind") == "evidence_report":
                for evidence_id, witness in historical.get("confirmed_witnesses", {}).items():
                    if key in (evidence_id, witness.get("witness")):
                        results.append({
                            "origin": "historical_run",
                            "run_id": historical_id,
                            "evidence_id": evidence_id,
                            "witness": witness.get("witness"),
                            "value": witness.get("value"),
                            "complete": witness.get("complete", False),
                            "truncation": witness.get("truncation", []),
                            "proof": witness.get("proof"),
                            "source_line": witness.get("source_line"),
                        })
    return results


def ensure_coq_environment(driver_name: str = "sertop") -> None:
    """Set Rocq library variables for a portable local toolchain layout."""
    try:
        driver_cls = core.resolve_driver("coq", driver_name)
    except (ValueError, ImportError):
        return
    binary = shutil.which(getattr(driver_cls, "BIN", driver_name))
    if not binary:
        return
    prefix = Path(binary).resolve().parents[1]
    library = prefix / "lib"
    if not (library / "coq").is_dir():
        return
    os.environ.setdefault("COQLIB", str(library / "coq"))
    os.environ.setdefault("COQCORELIB", str(library / "coq-core"))
    os.environ.setdefault("OCAMLPATH", str(library))


def record_source(source: str, *, source_path: PathLike = "evidence.v",
                  driver_name: str = "sertop",
                  driver_args: Optional[Sequence[str]] = None,
                  max_list_items: Optional[int] = DEFAULT_MAX_LIST_ITEMS,
                  max_output_chars: Optional[int] = DEFAULT_MAX_OUTPUT_CHARS,
                  run_id: Optional[str] = None, created_at: Optional[str] = None,
                  historical: Optional[Sequence[ReportInput]] = None,
                  echo_observer: bool = True,
                  auto_discover: bool = True) -> Dict[str, Any]:
    """Execute one Coq source once with Alectryon and build its evidence report."""
    ensure_coq_environment(driver_name)
    observer = EvidenceObserver(echo=echo_observer)
    driver_configs = core.DriverConfigs(
        core.DEFAULT_DRIVERS.copy(),
        {name: list(driver_args or ()) if name == driver_name else []
         for name in core.ALL_DRIVERS},
        observer,
    )
    driver_configs.language_drivers["coq"] = driver_name
    annotated = driver_configs.annotate_chunks(
        [source], "coq", Path(source_path), None, None)

    driver_info: Dict[str, Any] = {"name": driver_name}
    if observer.driver is not None:
        driver_info["class"] = observer.driver.__class__.__name__
        try:
            version = observer.driver.version_info()
            driver_info["version"] = f"{version.name} {version.version}"
        except Exception as exc:  # pragma: no cover - version probing is best effort
            driver_info["version_error"] = str(exc)
    return build_report(
        source, annotated, source_path=source_path, driver_name=driver_name,
        driver_info=driver_info, observer=observer,
        max_list_items=max_list_items, max_output_chars=max_output_chars,
        run_id=run_id, created_at=created_at, historical=historical,
        auto_discover=auto_discover,
    )


def record_file(path: PathLike, *, output: PathLike = "-",
                driver_name: str = "sertop",
                driver_args: Optional[Sequence[str]] = None,
                max_list_items: Optional[int] = DEFAULT_MAX_LIST_ITEMS,
                max_output_chars: Optional[int] = DEFAULT_MAX_OUTPUT_CHARS,
                run_id: Optional[str] = None,
                 historical: Optional[Sequence[ReportInput]] = None,
                 auto_discover: bool = True) -> Dict[str, Any]:
    source_path = Path(path)
    source = source_path.read_text(encoding="utf-8")
    report = record_source(
        source, source_path=source_path, driver_name=driver_name,
        driver_args=driver_args, max_list_items=max_list_items,
        max_output_chars=max_output_chars, run_id=run_id, historical=historical,
        auto_discover=auto_discover)
    if str(output) != "-":
        write_json_report(output, report)
    else:
        json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    return report


def _positive_limit(value: int, *, zero_means_unlimited: bool = True) -> Optional[int]:
    if value is None:
        return DEFAULT_MAX_LIST_ITEMS
    if value == 0 and zero_means_unlimited:
        return None
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m alectryon.evidence",
        description="Record and query Coq witness execution evidence.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    record = subparsers.add_parser("record", help="Run one Coq file and write an evidence report.")
    record.add_argument("input", help="Coq source file (.v)")
    record.add_argument("-o", "--output", default="-", help="Report JSON path (default: stdout)")
    record.add_argument("--driver", default="sertop",
                        choices=sorted(core.DRIVERS_BY_LANGUAGE["coq"]),
                        help="Alectryon Coq driver (default: sertop)")
    record.add_argument("--sertop-arg", action="append", default=[],
                        metavar="ARG", help="Extra argument for SerAPI")
    record.add_argument("--max-list-items", type=int, default=DEFAULT_MAX_LIST_ITEMS,
                        help="Maximum structured list items to retain (0 = unlimited)")
    record.add_argument("--max-output-chars", type=int, default=DEFAULT_MAX_OUTPUT_CHARS,
                        help="Maximum raw output characters per item (0 = unlimited)")
    record.add_argument("--run-id", default=None, help=argparse.SUPPRESS)
    record.add_argument("--historical", action="append", default=[],
                        metavar="REPORT_OR_ALECTRYON_JSON",
                        help="Prior evidence report or Alectryon JSON to keep as history")
    record.add_argument("--auto-discover", dest="auto_discover",
                        action="store_true", default=True,
                        help="Automatically record unmarked Compute commands and link them "
                             "to the nearest completed proof (default)")
    record.add_argument("--no-auto-discover", dest="auto_discover",
                        action="store_false",
                        help="Only record sentences carrying an alectryon-evidence directive")

    query = subparsers.add_parser("query", help="Query a saved evidence report without Coq.")
    query.add_argument("report", help="Evidence report JSON")
    query.add_argument("--key", help="Evidence id or witness name")
    query.add_argument("--run-id", help="Explicit historical run id")
    query.add_argument("--include-historical", action="store_true",
                       help="Search embedded historical runs as well")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "record":
        report = record_file(
            args.input, output=args.output, driver_name=args.driver,
            driver_args=args.sertop_arg,
            max_list_items=_positive_limit(args.max_list_items),
            max_output_chars=_positive_limit(args.max_output_chars),
            run_id=args.run_id, historical=args.historical or None,
            auto_discover=args.auto_discover)
        if args.output != "-":
            print(f"Wrote evidence report for run {report['current_run_id']} "
                  f"({len(report['confirmed_witnesses'])} confirmed witness(s)) to {args.output}")
        return 0

    report = load_json_report(args.report)
    if not args.key:
        print(json.dumps({
            "run_id": report.get("current_run_id"),
            "status": report.get("status"),
            "confirmed_witnesses": report.get("confirmed_witnesses", {}),
            "historical_run_ids": report.get("lineage", {}).get("historical_run_ids", []),
        }, ensure_ascii=False, indent=2))
        return 0
    matches = query_witness(
        report, args.key, run_id=args.run_id,
        include_historical=args.include_historical)
    print(json.dumps(matches, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
