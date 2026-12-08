"""
Independent delivery and re-verification for closed Pantograph proofs.

A :class:`ProofDelivery` is a small, JSON-serializable receipt for a proof
that was closed in an interactive :class:`pantograph.server.Server`.  The
receipt contains the original statement, the closed proof term returned by
``goal.print``, the relevant local context, and the exact Lean source checked
by a *fresh* Pantograph process.  It never contains goal-state ids or a REPL
transcript.

The main entry points are:

* :func:`export_proof` -- extract a closed proof from a live server and
  immediately re-check it in a new one-shot REPL session.
* :func:`verify_delivery` -- re-check a serialized delivery, optionally with
  consistently renamed binders or a omitted premise.
* :class:`FreshReplVerifier` -- the process boundary used for independent
  kernel/frontend checking.

Every candidate is represented as a :class:`ProofDelivery` even when it cannot
be consumed independently.  Callers should test
:attr:`ProofDelivery.independently_verifiable` and inspect
:attr:`ProofDelivery.reason`.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional, Sequence

from .expr import GoalState, Variable
from .message import Message, Position, Severity


DELIVERY_SCHEMA = 1
DEFAULT_WALL_TIMEOUT = 30.0
DEFAULT_MAX_MESSAGES = 20
DEFAULT_MAX_MESSAGE_CHARS = 4000


class DeliveryStatus(str, Enum):
    VERIFIED = "verified"
    REJECTED = "rejected"
    UNCHECKED = "unchecked"


class RejectReason(str, Enum):
    OPEN_GOALS = "open_goals"
    HAS_MVAR = "has_mvar"
    HAS_SORRY = "has_sorry"
    HAS_UNSAFE = "has_unsafe"
    NO_ROOT = "no_root"
    NO_CLOSED_ROOT = "no_closed_root"
    VERIFICATION_FAILED = "verification_failed"
    MISSING_PREMISE = "missing_premise"
    MISSING_DEPENDENCY = "missing_dependency"
    OUTPUT_TOO_LARGE = "output_too_large"
    KERNEL_TIMEOUT = "kernel_timeout"
    WALL_TIMEOUT = "wall_timeout"
    VERIFIER_UNAVAILABLE = "verifier_unavailable"
    INVALID_ARTIFACT = "invalid_artifact"

    def __str__(self) -> str:
        return self.value


def _origin_position() -> Position:
    return Position(line=0, column=0)


def _message_to_dict(message: Message) -> dict[str, Any]:
    return {
        "severity": str(message.severity),
        "pos": {
            "line": message.pos.line if message.pos else 0,
            "column": message.pos.column if message.pos else 0,
        },
        "posEnd": (
            {"line": message.pos_end.line, "column": message.pos_end.column}
            if message.pos_end is not None
            else None
        ),
        "data": message.data,
        "kind": message.kind,
    }


def _message_from_dict(payload: dict[str, Any]) -> Message:
    severity = payload.get("severity", "error")
    if isinstance(severity, Severity):
        parsed_severity = severity
    else:
        parsed_severity = Severity[str(severity).upper()]
    return Message(
        data=payload["data"],
        pos=Position.parse(payload.get("pos")) or _origin_position(),
        pos_end=Position.parse(payload.get("posEnd")),
        severity=parsed_severity,
        kind=payload.get("kind"),
    )


@dataclass(frozen=True)
class LocalContextItem:
    """One local binder needed to explain or reconstruct a proof context."""

    name: str
    type: str
    implicit: bool = False
    value: Optional[str] = None

    @classmethod
    def from_variable(cls, variable: Variable, implicit: bool = False) -> "LocalContextItem":
        return cls(
            name=variable.name or "_",
            type=variable.t,
            implicit=implicit,
            value=variable.v,
        )

    def render_binder(self, name: Optional[str] = None) -> str:
        display_name = name or self.name
        if self.value is not None:
            return f"let {display_name} : {self.type} := {self.value}"
        if self.implicit:
            return f"{{{display_name} : {self.type}}}"
        return f"({display_name} : {self.type})"

    def render(self, name_map: Optional[dict[str, str]] = None) -> str:
        """Render the binder, optionally applying one consistent rename."""
        mapping = name_map or {}
        return self.render_binder(mapping.get(self.name, self.name))

    def describe(self) -> str:
        binder = "implicit " if self.implicit else "explicit "
        value = f" := {self.value}" if self.value is not None else ""
        return f"{self.name} : {self.type} ({binder}binder){value}"

    def __str__(self) -> str:
        return self.describe()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "implicit": self.implicit,
            "value": self.value,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "LocalContextItem":
        return cls(
            name=payload["name"],
            type=payload["type"],
            implicit=bool(payload.get("implicit", False)),
            value=payload.get("value"),
        )


LocalHypothesis = LocalContextItem


@dataclass(frozen=True)
class VerificationReport:
    """Result of checking one source in a fresh Lean/Pantograph process."""

    ok: bool
    reason: Optional[RejectReason] = None
    messages: tuple[Message, ...] = ()
    missing_symbols: tuple[str, ...] = ()
    duration_seconds: float = 0.0
    source_sha256: str = ""
    source_bytes: int = 0
    response_bytes: int = 0
    max_heartbeats: Optional[int] = None
    wall_timeout_seconds: float = DEFAULT_WALL_TIMEOUT
    verifier_path: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "reason": self.reason.value if self.reason is not None else None,
            "messages": [_message_to_dict(message) for message in self.messages],
            "missingSymbols": list(self.missing_symbols),
            "durationSeconds": round(self.duration_seconds, 6),
            "sourceSha256": self.source_sha256,
            "sourceBytes": self.source_bytes,
            "responseBytes": self.response_bytes,
            "maxHeartbeats": self.max_heartbeats,
            "wallTimeoutSeconds": self.wall_timeout_seconds,
            "verifierPath": self.verifier_path,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "VerificationReport":
        reason = payload.get("reason")
        return cls(
            ok=bool(payload.get("ok", False)),
            reason=RejectReason(reason) if reason else None,
            messages=tuple(_message_from_dict(item) for item in payload.get("messages", [])),
            missing_symbols=tuple(payload.get("missingSymbols", [])),
            duration_seconds=float(payload.get("durationSeconds", 0.0)),
            source_sha256=payload.get("sourceSha256", ""),
            source_bytes=int(payload.get("sourceBytes", 0)),
            response_bytes=int(payload.get("responseBytes", 0)),
            max_heartbeats=payload.get("maxHeartbeats"),
            wall_timeout_seconds=float(payload.get("wallTimeoutSeconds", DEFAULT_WALL_TIMEOUT)),
            verifier_path=payload.get("verifierPath"),
        )


@dataclass(frozen=True)
class ProofDelivery:
    """A portable proof delivery with an explicit independent-check verdict."""

    name: str
    statement: str
    proof: Optional[str] = None
    source: Optional[str] = None
    context: tuple[LocalContextItem, ...] = ()
    context_target: Optional[str] = None
    context_proof: Optional[str] = None
    imports: tuple[str, ...] = ("Init",)
    status: DeliveryStatus = DeliveryStatus.UNCHECKED
    reason: Optional[RejectReason] = None
    detail: Optional[str] = None
    report: Optional[VerificationReport] = None
    output_size: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)
    schema_version: int = DELIVERY_SCHEMA

    @property
    def independently_verifiable(self) -> bool:
        return (
            self.status is DeliveryStatus.VERIFIED
            and self.report is not None
            and self.report.ok
            and self.reason is None
        )

    @property
    def succeeded(self) -> bool:
        return self.independently_verifiable

    # Compatibility names used by the original ``pantograph.export`` API.
    @property
    def target(self) -> str:
        return self.context_target or self.statement

    @property
    def hypotheses(self) -> tuple[LocalContextItem, ...]:
        return self.context

    @property
    def goals_closed(self) -> bool:
        return self.independently_verifiable

    @property
    def reject_reason(self) -> Optional[RejectReason]:
        return self.reason

    @property
    def verification_source(self) -> Optional[str]:
        return self.source

    @property
    def verification_messages(self) -> tuple[Message, ...]:
        return self.report.messages if self.report is not None else ()

    @property
    def verification_seconds(self) -> Optional[float]:
        return self.report.duration_seconds if self.report is not None else None

    @property
    def feedback(self) -> list[str]:
        result = [str(message) for message in self.verification_messages]
        if self.reason is not None:
            result.append(f"rejected: {self.reason.value}")
        return result

    @property
    def context_description(self) -> str:
        return "\n".join(item.describe() for item in self.context)

    def render_primary_source(self) -> str:
        if self.source is not None:
            return self.source
        if self.proof is None:
            raise ValueError("Cannot render a theorem without a closed proof term")
        return render_primary_source(self.name, self.statement, self.proof)

    def render_context_source(
        self,
        name_map: Optional[dict[str, str]] = None,
        omitted: Optional[set[str] | Sequence[str]] = None,
        target: Optional[str] = None,
        proof: Optional[str] = None,
    ) -> str:
        omitted_names = set(omitted or ())
        items = tuple(item for item in self.context if item.name not in omitted_names)
        binders = " ".join(item.render_binder() for item in items)
        checked_target = target if target is not None else (self.context_target or self.statement)
        checked_proof = proof if proof is not None else (self.context_proof or self.proof)
        if checked_proof is None:
            raise ValueError("Cannot render a context theorem without a proof term")
        head = f"theorem {self.name}"
        if binders:
            head = f"{head} {binders}"
        source = f"{head} : {checked_target} := {checked_proof}\n"
        if name_map:
            source = rename_identifiers(source, name_map)
        return source

    def to_export(self):
        """Return the original ``ProofExport`` compatibility view."""
        from .export import _from_delivery

        return _from_delivery(self)

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "schemaVersion": self.schema_version,
            "name": self.name,
            "statement": self.statement,
            "proof": self.proof,
            "source": self.source,
            "context": [item.to_dict() for item in self.context],
            "contextTarget": self.context_target,
            "contextProof": self.context_proof,
            "imports": list(self.imports),
            "status": self.status.value,
            "independentlyVerifiable": self.independently_verifiable,
            "rejectReason": self.reason.value if self.reason is not None else None,
            "detail": self.detail,
            "verification": self.report.to_dict() if self.report is not None else None,
            "outputSize": self.output_size,
            "metadata": dict(self.metadata),
        }
        # Small compatibility aliases for callers written against the
        # original ``pantograph.export`` naming.  They contain no REPL history.
        payload.update({
            "target": self.target,
            "hypotheses": [item.to_dict() for item in self.context],
            "goalsClosed": self.goals_closed,
            "independently_verifiable": self.independently_verifiable,
            "reject_reason": self.reason.value if self.reason is not None else None,
            "verificationSource": self.source,
            "verificationMessages": payload["verification"]["messages"]
            if payload["verification"] is not None
            else [],
            "verificationSeconds": self.verification_seconds,
        })
        return payload

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent, sort_keys=True)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ProofDelivery":
        status_value = payload.get("status")
        if status_value is None:
            verified_flag = payload.get(
                "independentlyVerifiable",
                payload.get("independently_verifiable", False),
            )
            status = (
                DeliveryStatus.VERIFIED
                if verified_flag
                else DeliveryStatus.REJECTED
            )
        else:
            status = DeliveryStatus(status_value)
        reason_value = payload.get("rejectReason", payload.get("reject_reason"))
        report_payload = payload.get("verification")
        statement = payload.get("statement", payload.get("target", ""))
        context_payload = payload.get("context", payload.get("hypotheses", []))
        source = payload.get("source", payload.get("verificationSource"))
        context_target = payload.get("contextTarget", payload.get("target"))
        context_proof = payload.get("contextProof")
        if context_proof is None and "hypotheses" in payload:
            context_proof = payload.get("proof")
        return cls(
            schema_version=int(payload.get("schemaVersion", DELIVERY_SCHEMA)),
            name=payload["name"],
            statement=statement,
            proof=payload.get("proof"),
            source=source,
            context=tuple(
                LocalContextItem.from_dict(item)
                for item in context_payload
            ),
            context_target=context_target,
            context_proof=context_proof,
            imports=tuple(payload.get("imports", ["Init"])),
            status=status,
            reason=RejectReason(reason_value) if reason_value else None,
            detail=payload.get("detail"),
            report=VerificationReport.from_dict(report_payload) if report_payload else None,
            output_size=int(payload.get("outputSize", 0)),
            metadata=dict(payload.get("metadata", {})),
        )


def render_primary_source(name: str, statement: str, proof: str) -> str:
    return f"theorem {name} : {statement} := {proof}\n"


def rename_identifiers(source: str, mapping: dict[str, str]) -> str:
    """Rename whole Lean identifiers consistently in a short generated source."""
    if not mapping:
        return source
    keys = sorted(mapping, key=len, reverse=True)
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(key) for key in keys) + r")(?!\w)")
    return pattern.sub(lambda match: mapping[match.group(0)], source)


def extract_implicit_names(proof: str, known_names: Optional[set[str]] = None) -> set[str]:
    """Infer names printed in ``{...}`` / ``⦃...⦄`` binder prefixes."""
    text = proof.strip()
    if not text.startswith("fun"):
        return set()
    prefix = text[3:]
    arrow = prefix.find("=>")
    if arrow >= 0:
        prefix = prefix[:arrow]
    implicit: set[str] = set()
    for group_match in re.finditer(r"[{\u2983](.*?)[}\u2984]", prefix):
        for token in re.findall(r"[^\s():]+", group_match.group(1)):
            name = token.rstrip(":")
            if not name or name == "_":
                continue
            if known_names is None or name in known_names:
                implicit.add(name)
    return implicit


_BINDER_OPEN = {"(": ")", "{": "}", "[": "]", "\u2983": "\u2984"}


def _split_fun_prefix(proof: str) -> Optional[tuple[list[tuple[int, int, str]], int]]:
    """Split the leading ``fun`` binders from a pretty-printed root term."""
    text = proof.strip()
    if not text.startswith("fun") or not text[3:4].isspace():
        return None
    rest = text[3:]
    groups: list[tuple[int, int, str]] = []
    index = 0
    while index < len(rest):
        while index < len(rest) and rest[index].isspace():
            index += 1
        if index >= len(rest):
            return None
        if rest.startswith("=>", index):
            return groups, index + 2
        start = index
        opener = rest[index]
        if opener in _BINDER_OPEN:
            closer = _BINDER_OPEN[opener]
            depth = 1
            index += 1
            while index < len(rest):
                if rest[index] == opener:
                    depth += 1
                elif rest[index] == closer:
                    depth -= 1
                    if depth == 0:
                        index += 1
                        break
                index += 1
            else:
                return None
        else:
            while (
                index < len(rest)
                and not rest[index].isspace()
                and rest[index] not in _BINDER_OPEN
                and not rest.startswith("=>", index)
            ):
                index += 1
        groups.append((start, index, rest[start:index].strip()))
    return None


def _binder_names(binder: str) -> list[str]:
    if binder == "_":
        return ["_"]
    if binder[:1] in _BINDER_OPEN:
        binder = binder[1:-1]
    before_colon = binder.split(":", 1)[0].strip()
    names: list[str] = []
    for token in re.split(r"\s+", before_colon):
        cleaned = token.strip("(){}[]\u2983\u2984")
        if cleaned and cleaned not in {"_", "fun", "=>"}:
            names.append(cleaned)
    return names or ["_"]


def strip_context_binders(proof: str, context_names: Sequence[str]) -> Optional[str]:
    """
    Remove the leading lambdas that correspond to a reconstructed local context.

    ``goal.print`` returns a closed root term such as
    ``fun α A B C hAB hBC ⦃x⦄ hx => hBC (hAB hx)``.  A theorem that declares the
    local context as binders instead needs ``fun ⦃x⦄ hx => hBC (hAB hx)`` as
    its proof.  If the printed prefix does not match the recorded context the
    function returns ``None`` and the caller can reject rather than guess.
    """
    names = list(context_names)
    if not names:
        return proof
    parsed = _split_fun_prefix(proof)
    if parsed is None:
        return None
    groups, _body_start = parsed
    consumed = 0
    name_index = 0
    for start, end, binder in groups:
        binder_names = _binder_names(binder)
        if not binder_names:
            break
        expected = names[name_index:name_index + len(binder_names)]
        if binder_names != expected:
            break
        name_index += len(binder_names)
        consumed += 1
    if name_index < len(names):
        return None
    if consumed == 0:
        return proof
    remaining_start = 3 + groups[consumed - 1][1]
    remaining = proof.strip()[remaining_start:].strip()
    if not remaining:
        return None
    if len(groups) > consumed:
        return "fun " + remaining
    if remaining.startswith("=>"):
        body = remaining[2:].strip()
        return body or None
    return remaining


def context_from_state(
    state: Optional[GoalState],
    proof: Optional[str] = None,
) -> tuple[LocalContextItem, ...]:
    if state is None or not state.goals:
        return ()
    goal = state.goals[0]
    known = {variable.name for variable in goal.variables if variable.name}
    implicit_names = extract_implicit_names(proof, known) if proof else set()
    return tuple(
        LocalContextItem.from_variable(variable, implicit=variable.name in implicit_names)
        for variable in goal.variables
    )


def audit_single_theorem_source(source: str, expected_name: Optional[str] = None) -> list[str]:
    """Reject delivery sources that smuggle in extra declarations or axioms."""
    errors: list[str] = []
    declaration_keywords = (
        "axiom",
        "constant",
        "opaque",
        "unsafe",
        "def",
        "abbrev",
        "instance",
        "class",
        "inductive",
        "structure",
        "theorem",
        "lemma",
        "example",
    )
    declarations: list[tuple[str, str]] = []
    for line_number, line in enumerate(source.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        match = re.match(r"(?:@\[[^\]]*\]\s*)*(?:(?:public|private|protected)\s+)*([A-Za-z_][A-Za-z0-9_']*)", stripped)
        if not match:
            continue
        keyword = match.group(1)
        if keyword in declaration_keywords:
            name_match = re.match(
                r"(?:@\[[^\]]*\]\s*)*(?:(?:public|private|protected)\s+)*"
                + re.escape(keyword)
                + r"\s+([A-Za-z_][A-Za-z0-9_']*)",
                stripped,
            )
            declarations.append((keyword, name_match.group(1) if name_match else "<anonymous>"))
    theorem_count = sum(keyword in {"theorem", "lemma"} for keyword, _ in declarations)
    if theorem_count != 1:
        errors.append(f"expected exactly one theorem/lemma, found {theorem_count}")
    for keyword, name in declarations:
        if keyword not in {"theorem", "lemma"}:
            errors.append(f"delivery source contains unsupported declaration `{keyword} {name}`")
    if expected_name is not None:
        names = [name for keyword, name in declarations if keyword in {"theorem", "lemma"}]
        if names and names[0] != expected_name:
            errors.append(f"theorem name {names[0]!r} does not match delivery name {expected_name!r}")
    return errors


class FreshReplVerifier:
    """
    One-shot synchronous Pantograph REPL used only for independent verification.

    Each :meth:`check` spawns a new process, sends one ``frontend.process``
    command, reads the single JSON response, and terminates the process.  No
    command history or goal state from the exporting session is reused.
    """

    def __init__(
        self,
        repl_path: Optional[str | Path] = None,
        project_path: Optional[str | Path] = None,
        imports: Sequence[str] = ("Init",),
        lean_path: Optional[str] = None,
        core_options: Sequence[str] = (),
        wall_timeout: float = DEFAULT_WALL_TIMEOUT,
        max_messages: int = DEFAULT_MAX_MESSAGES,
        max_message_chars: int = DEFAULT_MAX_MESSAGE_CHARS,
    ):
        self.repl_path = Path(repl_path) if repl_path is not None else self.default_repl_path()
        self.project_path = Path(project_path) if project_path is not None else Path(__file__).resolve().parent
        self.imports = tuple(imports)
        self.lean_path = lean_path
        self.core_options = tuple(core_options)
        self.wall_timeout = float(wall_timeout)
        self.max_messages = int(max_messages)
        self.max_message_chars = int(max_message_chars)

    @staticmethod
    def default_repl_path() -> Path:
        package_dir = Path(__file__).resolve().parent
        for candidate in ("pantograph-repl.exe", "pantograph-repl"):
            path = package_dir / candidate
            if path.exists():
                return path
        return package_dir / "pantograph-repl"

    @classmethod
    def from_server(cls, server: Any, **overrides: Any) -> "FreshReplVerifier":
        kwargs: dict[str, Any] = {
            "repl_path": getattr(server, "proc_path", None),
            "project_path": getattr(server, "project_path", None),
            "imports": getattr(server, "imports", ("Init",)),
            "lean_path": getattr(server, "lean_path", None),
            "core_options": getattr(server, "core_options", ()),
            "wall_timeout": float(getattr(server, "timeout", DEFAULT_WALL_TIMEOUT) or DEFAULT_WALL_TIMEOUT),
        }
        kwargs.update(overrides)
        return cls(**kwargs)

    def _argv(self, max_heartbeats: Optional[int] = None) -> list[str]:
        options: list[str] = []
        for option in self.core_options:
            option_text = option[2:] if option.startswith("--") else option
            if option_text:
                options.append(option_text)
        if max_heartbeats is not None:
            options = [
                option
                for option in options
                if option.split("=", 1)[0] != "maxHeartbeats"
            ]
            options.append(f"maxHeartbeats={int(max_heartbeats)}")
        return [
            str(self.repl_path),
            *self.imports,
            *[f"--{option}" for option in options],
        ]

    def _unavailable(
        self,
        reason: RejectReason,
        detail: str,
        started: float,
        *,
        max_heartbeats: Optional[int],
        source: str,
        wall_timeout: Optional[float] = None,
        missing_symbols: Sequence[str] = (),
    ) -> VerificationReport:
        message = Message(
            data=detail[: self.max_message_chars],
            pos=_origin_position(),
            severity=Severity.ERROR,
        )
        return VerificationReport(
            ok=False,
            reason=reason,
            messages=(message,),
            missing_symbols=tuple(missing_symbols),
            duration_seconds=time.monotonic() - started,
            source_sha256=hashlib.sha256(source.encode("utf-8")).hexdigest(),
            source_bytes=len(source.encode("utf-8")),
            max_heartbeats=max_heartbeats,
            wall_timeout_seconds=float(wall_timeout if wall_timeout is not None else self.wall_timeout),
            verifier_path=str(self.repl_path),
        )

    def check(
        self,
        source: str,
        *,
        max_heartbeats: Optional[int] = None,
        wall_timeout: Optional[float] = None,
    ) -> VerificationReport:
        started = time.monotonic()
        timeout = float(wall_timeout if wall_timeout is not None else self.wall_timeout)
        source_bytes = len(source.encode("utf-8"))
        source_hash = hashlib.sha256(source.encode("utf-8")).hexdigest()

        if not self.repl_path.exists():
            return self._unavailable(
                RejectReason.VERIFIER_UNAVAILABLE,
                f"Pantograph REPL executable does not exist: {self.repl_path}",
                started,
                max_heartbeats=max_heartbeats,
                source=source,
            )

        env = dict(os.environ)
        if self.lean_path:
            env["LEAN_PATH"] = self.lean_path
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            process = subprocess.Popen(
                self._argv(max_heartbeats),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(self.project_path),
                env=env,
                creationflags=creation_flags,
            )
        except OSError as exc:
            return self._unavailable(
                RejectReason.VERIFIER_UNAVAILABLE,
                f"could not start fresh Pantograph session: {exc}",
                started,
                max_heartbeats=max_heartbeats,
                source=source,
            )

        timed_out = {"value": False}

        def kill_on_timeout() -> None:
            timed_out["value"] = True
            try:
                process.kill()
            except OSError:
                pass

        timer = threading.Timer(timeout, kill_on_timeout)
        timer.daemon = True
        timer.start()
        line = b""
        try:
            ready = process.stdout.readline() if process.stdout is not None else b""
            if not ready or ready.strip() != b"ready.":
                try:
                    _, stderr = process.communicate(timeout=2.0)
                except Exception:
                    stderr = b""
                timer.cancel()
                detail = (stderr or ready or b"").decode("utf-8", errors="replace").strip()
                if not detail:
                    detail = "fresh Pantograph session did not emit ready signal"
                if timed_out["value"]:
                    reason = RejectReason.WALL_TIMEOUT
                    detail = f"fresh Pantograph session exceeded {timeout:g}s before becoming ready"
                elif re.search(
                    r"object file|unknown module|does not exist|failed to import|module .* not found",
                    detail,
                    re.IGNORECASE,
                ):
                    reason = RejectReason.MISSING_DEPENDENCY
                else:
                    reason = RejectReason.VERIFIER_UNAVAILABLE
                missing = tuple(
                    symbol for symbol in self.imports if symbol and symbol in detail
                )
                return self._unavailable(
                    reason,
                    detail,
                    started,
                    max_heartbeats=max_heartbeats,
                    source=source,
                    wall_timeout=timeout,
                    missing_symbols=missing,
                )

            payload = {
                "file": source,
                "readHeader": False,
                "inheritEnv": False,
                "newConstants": False,
            }
            if max_heartbeats is not None:
                payload["options"] = {"maxHeartbeats": int(max_heartbeats)}
            command = "frontend.process " + json.dumps(payload, ensure_ascii=False) + "\n"
            assert process.stdin is not None
            process.stdin.write(command.encode("utf-8"))
            process.stdin.flush()
            line = process.stdout.readline() if process.stdout is not None else b""
            timer.cancel()

            if not line:
                detail = "fresh Pantograph session closed before returning a verification response"
                reason = RejectReason.WALL_TIMEOUT if timed_out["value"] else RejectReason.VERIFIER_UNAVAILABLE
                return self._unavailable(
                    reason,
                    detail,
                    started,
                    max_heartbeats=max_heartbeats,
                    source=source,
                    wall_timeout=timeout,
                )

            try:
                process.stdin.close()
                process.terminate()
                process.communicate(timeout=2.0)
            except Exception:
                try:
                    process.kill()
                    process.communicate(timeout=2.0)
                except Exception:
                    pass
        finally:
            timer.cancel()
            if process.poll() is None:
                try:
                    process.kill()
                    process.communicate(timeout=2.0)
                except Exception:
                    pass

        response_text = line.decode("utf-8", errors="replace").strip()
        try:
            response = json.loads(response_text)
        except json.JSONDecodeError as exc:
            return self._unavailable(
                RejectReason.VERIFIER_UNAVAILABLE,
                f"invalid JSON from fresh Pantograph session: {exc}; response: {response_text[:1000]}",
                started,
                max_heartbeats=max_heartbeats,
                source=source,
                wall_timeout=timeout,
            )

        if isinstance(response, dict) and "error" in response:
            detail = response.get("desc") or response.get("error") or str(response)
            reason = RejectReason.VERIFIER_UNAVAILABLE
            if re.search(r"maxHeartbeats|maximum heartbeats|timeout", str(detail), re.IGNORECASE):
                reason = RejectReason.KERNEL_TIMEOUT
            return self._unavailable(
                reason,
                str(detail),
                started,
                max_heartbeats=max_heartbeats,
                source=source,
                wall_timeout=timeout,
            )

        messages: list[Message] = []
        missing_symbols: list[str] = []
        for unit in response.get("units", []):
            for raw_message in unit.get("messages", []):
                try:
                    message = Message.parse(raw_message)
                except Exception:
                    continue
                if len(messages) >= self.max_messages:
                    break
                if len(message.data) > self.max_message_chars:
                    message = dataclasses.replace(
                        message,
                        data=message.data[: self.max_message_chars] + "…",
                    )
                messages.append(message)
                for symbol in re.findall(r"Unknown identifier `([^`]+)`", message.data):
                    if symbol not in missing_symbols:
                        missing_symbols.append(symbol)

        reason: Optional[RejectReason] = None
        joined = "\n".join(message.data for message in messages)
        if any(message.kind == "hasSorry" or "declaration uses `sorry`" in message.data for message in messages):
            reason = RejectReason.HAS_SORRY
        elif any(message.severity is Severity.ERROR for message in messages):
            if re.search(r"maximum heartbeats|heartbeat|kernel timeout|canceled|cancelled", joined, re.IGNORECASE):
                reason = RejectReason.KERNEL_TIMEOUT
            elif re.search(
                r"unknown identifier|unknown module|object file|does not exist|failed to import|could not find",
                joined,
                re.IGNORECASE,
            ):
                reason = RejectReason.MISSING_DEPENDENCY
            else:
                reason = RejectReason.VERIFICATION_FAILED

        return VerificationReport(
            ok=reason is None,
            reason=reason,
            messages=tuple(messages),
            missing_symbols=tuple(missing_symbols),
            duration_seconds=time.monotonic() - started,
            source_sha256=source_hash,
            source_bytes=source_bytes,
            response_bytes=len(line),
            max_heartbeats=max_heartbeats,
            wall_timeout_seconds=timeout,
            verifier_path=str(self.repl_path),
        )


def _rejected_delivery(
    *,
    name: str,
    statement: str,
    reason: RejectReason,
    detail: str,
    proof: Optional[str] = None,
    source: Optional[str] = None,
    context: Sequence[LocalContextItem] = (),
    context_target: Optional[str] = None,
    context_proof: Optional[str] = None,
    imports: Sequence[str] = ("Init",),
    output_size: int = 0,
    metadata: Optional[dict[str, Any]] = None,
    report: Optional[VerificationReport] = None,
) -> ProofDelivery:
    return ProofDelivery(
        name=name,
        statement=statement,
        proof=proof,
        source=source,
        context=tuple(context),
        context_target=context_target,
        context_proof=context_proof,
        imports=tuple(imports),
        status=DeliveryStatus.REJECTED,
        reason=reason,
        detail=detail,
        report=report,
        output_size=output_size,
        metadata=dict(metadata or {}),
    )


def _state_target(state: Optional[GoalState]) -> Optional[str]:
    if state is None or not state.goals:
        return None
    return state.goals[0].target


def export_proof(
    server: Any,
    name: Optional[str] = None,
    state: Optional[GoalState] = None,
    *,
    closed_state: Optional[GoalState] = None,
    origin_state: Optional[GoalState] = None,
    statement: Optional[str] = None,
    context_state: Optional[GoalState] = None,
    context_proof: Optional[str] = None,
    context_target: Optional[str] = None,
    verifier: Optional[FreshReplVerifier] = None,
    imports: Optional[Sequence[str]] = None,
    max_heartbeats: Optional[int] = None,
    wall_timeout: Optional[float] = None,
    max_output_size: Optional[int] = None,
    verify: bool = True,
    metadata: Optional[dict[str, Any]] = None,
) -> ProofDelivery:
    """
    Extract the proof closing ``closed_state`` from ``server`` and verify it
    in a fresh session.

    The originating server is used only for ``goal.print``.  The exported
    receipt is checked by a separate :class:`FreshReplVerifier` process.  This
    function does not delete or modify the exported goal state, so repeated
    exports from one interactive session remain queryable.
    """
    if hasattr(name, "state_id"):
        if isinstance(state, str):
            name, state = state, name
        elif state is None:
            state, name = name, None
    if isinstance(state, str) and hasattr(name, "state_id"):
        name, state = state, name
    if not isinstance(name, str) or not name:
        raise ValueError("export_proof requires a non-empty delivery name")

    target_state = closed_state if closed_state is not None else state
    if target_state is None:
        raise ValueError("export_proof requires closed_state or state")

    resolved_imports = tuple(imports or getattr(server, "imports", None) or ("Init",))
    export_metadata = dict(metadata or {})

    printed = server.run("goal.print", {
        "stateId": target_state.state_id,
        "rootExpr": True,
        "goals": True,
    })
    proof = None
    if isinstance(printed, dict) and "error" not in printed:
        root_payload = printed.get("root")
        proof = root_payload.get("pp") if isinstance(root_payload, dict) else root_payload

    resolved_statement = statement
    if resolved_statement is None:
        resolved_statement = _state_target(origin_state)
    if resolved_statement is None:
        statements = getattr(server, "_state_statements", {})
        for known_state in (origin_state, context_state, target_state):
            if known_state is None:
                continue
            known = statements.get(getattr(known_state, "state_id", None))
            if known is not None:
                resolved_statement = known
                break
    if resolved_statement is None:
        resolved_statement = (
            _state_target(context_state)
            or _state_target(target_state)
        )
    if resolved_statement is None and proof is not None:
        try:
            resolved_statement = str(server.expr_type(proof))
        except Exception:
            pass
    if resolved_statement is None:
        resolved_statement = context_target or ""

    context_source_state = context_state
    if context_source_state is None and origin_state is not None and origin_state.goals:
        context_source_state = origin_state
    if context_source_state is None and target_state.goals:
        context_source_state = target_state
    context = context_from_state(context_source_state, proof=proof)
    checked_context_target = context_target or _state_target(context_source_state)
    if context_proof is None and proof is not None and context and checked_context_target:
        derived = strip_context_binders(proof, [item.name for item in context])
        if derived is not None:
            context_proof = derived
    if isinstance(printed, dict) and "error" in printed:
        detail = printed.get("desc") or str(printed)
        return _rejected_delivery(
            name=name,
            statement=resolved_statement,
            reason=RejectReason.NO_CLOSED_ROOT,
            detail=f"goal.print failed: {detail}",
            context=context,
            context_target=checked_context_target,
            context_proof=context_proof,
            imports=resolved_imports,
            metadata=export_metadata,
        )

    printed_goals = printed.get("goals") if isinstance(printed, dict) else None
    active_goals = printed_goals if printed_goals is not None else list(getattr(target_state, "goals", []))

    if active_goals:
        first = active_goals[0]
        if isinstance(first, dict):
            goal_summary = first.get("target", {}).get("pp", str(first))
        else:
            goal_summary = getattr(first, "target", str(first))
        return _rejected_delivery(
            name=name,
            statement=resolved_statement,
            reason=RejectReason.OPEN_GOALS,
            detail=f"state still has {len(active_goals)} open goal(s); first target: {goal_summary}",
            proof=proof,
            context=context,
            context_target=checked_context_target,
            context_proof=context_proof,
            imports=resolved_imports,
            metadata=export_metadata,
        )

    if proof is None:
        return _rejected_delivery(
            name=name,
            statement=resolved_statement,
            reason=RejectReason.NO_CLOSED_ROOT,
            detail="goal.print returned no root expression",
            context=context,
            context_target=checked_context_target,
            context_proof=context_proof,
            imports=resolved_imports,
            metadata=export_metadata,
        )

    if printed.get("rootHasMVar") or "?m." in proof:
        return _rejected_delivery(
            name=name,
            statement=resolved_statement,
            reason=RejectReason.HAS_MVAR,
            detail="closed-looking root still contains metavariables",
            proof=proof,
            context=context,
            context_target=checked_context_target,
            context_proof=context_proof,
            imports=resolved_imports,
            metadata=export_metadata,
        )

    if printed.get("rootHasSorry") or "sorry" in proof:
        return _rejected_delivery(
            name=name,
            statement=resolved_statement,
            reason=RejectReason.HAS_SORRY,
            detail="root expression contains sorry",
            proof=proof,
            context=context,
            context_target=checked_context_target,
            context_proof=context_proof,
            imports=resolved_imports,
            metadata=export_metadata,
        )

    if printed.get("rootHasUnsafe"):
        return _rejected_delivery(
            name=name,
            statement=resolved_statement,
            reason=RejectReason.HAS_UNSAFE,
            detail="root expression contains unsafe declarations",
            proof=proof,
            context=context,
            context_target=checked_context_target,
            context_proof=context_proof,
            imports=resolved_imports,
            metadata=export_metadata,
        )

    source = render_primary_source(name, resolved_statement, proof)
    output_size = len(source.encode("utf-8"))
    if max_output_size is not None and output_size > int(max_output_size):
        return _rejected_delivery(
            name=name,
            statement=resolved_statement,
            reason=RejectReason.OUTPUT_TOO_LARGE,
            detail=f"rendered source is {output_size} bytes; limit is {int(max_output_size)}",
            proof=proof,
            source=source,
            context=context,
            context_target=checked_context_target,
            context_proof=context_proof,
            imports=resolved_imports,
            output_size=output_size,
            metadata=export_metadata,
        )

    delivery = ProofDelivery(
        name=name,
        statement=resolved_statement,
        proof=proof,
        source=source,
        context=context,
        context_target=checked_context_target,
        context_proof=context_proof,
        imports=resolved_imports,
        status=DeliveryStatus.UNCHECKED,
        output_size=output_size,
        metadata=export_metadata,
    )
    if not verify:
        return delivery

    active_verifier = verifier or FreshReplVerifier.from_server(server)
    report = active_verifier.check(
        source,
        max_heartbeats=max_heartbeats,
        wall_timeout=wall_timeout,
    )
    return _delivery_from_report(delivery, report)


def _delivery_from_report(delivery: ProofDelivery, report: VerificationReport) -> ProofDelivery:
    if report.ok:
        return dataclasses.replace(
            delivery,
            status=DeliveryStatus.VERIFIED,
            reason=None,
            detail=None,
            report=report,
        )
    reason = report.reason or RejectReason.VERIFICATION_FAILED
    detail = "; ".join(str(message) for message in report.messages[:3]) or reason.value
    return dataclasses.replace(
        delivery,
        status=DeliveryStatus.REJECTED,
        reason=reason,
        detail=detail,
        report=report,
    )


def verify_delivery(
    delivery: ProofDelivery,
    verifier: Optional[FreshReplVerifier] = None,
    *,
    renames: Optional[dict[str, str]] = None,
    omitted_context: Optional[set[str] | Sequence[str]] = None,
    use_context: bool = False,
    max_heartbeats: Optional[int] = None,
    wall_timeout: Optional[float] = None,
    max_output_size: Optional[int] = None,
) -> ProofDelivery:
    """
    Re-check a serialized delivery in a fresh session.

    ``renames`` applies one consistent identifier renaming to the checked
    source.  ``omitted_context`` removes local premise binders when rendering
    the context form; references to removed names then fail in Lean and the
    result is marked non-consumable.
    """
    use_context_source = use_context or bool(omitted_context)
    if use_context_source and delivery.context and delivery.context_target and delivery.context_proof:
        source = delivery.render_context_source(
            name_map=renames,
            omitted=omitted_context,
        )
        variant = "context"
    else:
        try:
            source = delivery.render_primary_source()
        except ValueError as exc:
            detail = str(exc)
            report = VerificationReport(
                ok=False,
                reason=RejectReason.NO_ROOT,
                messages=(Message(data=detail, pos=_origin_position(), severity=Severity.ERROR),),
                source_bytes=0,
                wall_timeout_seconds=float(wall_timeout or DEFAULT_WALL_TIMEOUT),
                verifier_path=str(verifier.repl_path) if verifier is not None else None,
            )
            return dataclasses.replace(
                delivery,
                status=DeliveryStatus.REJECTED,
                reason=RejectReason.NO_ROOT,
                detail=detail,
                report=report,
            )
        if renames:
            source = rename_identifiers(source, renames)
        variant = "primary"

    output_size = len(source.encode("utf-8"))
    if max_output_size is not None and output_size > int(max_output_size):
        report = VerificationReport(
            ok=False,
            reason=RejectReason.OUTPUT_TOO_LARGE,
            source_sha256=hashlib.sha256(source.encode("utf-8")).hexdigest(),
            source_bytes=output_size,
            max_heartbeats=max_heartbeats,
            wall_timeout_seconds=float(wall_timeout or DEFAULT_WALL_TIMEOUT),
            verifier_path=str(verifier.repl_path) if verifier is not None else None,
        )
        return dataclasses.replace(
            delivery,
            source=source,
            output_size=output_size,
            status=DeliveryStatus.REJECTED,
            reason=RejectReason.OUTPUT_TOO_LARGE,
            detail=f"rendered source is {output_size} bytes; limit is {int(max_output_size)}",
            report=report,
        )

    expected_name = (renames or {}).get(delivery.name, delivery.name)
    audit_errors = audit_single_theorem_source(source, expected_name=expected_name)
    if audit_errors:
        detail = "; ".join(audit_errors)
        report = VerificationReport(
            ok=False,
            reason=RejectReason.INVALID_ARTIFACT,
            messages=(Message(data=detail, pos=_origin_position(), severity=Severity.ERROR),),
            source_sha256=hashlib.sha256(source.encode("utf-8")).hexdigest(),
            source_bytes=output_size,
            max_heartbeats=max_heartbeats,
            wall_timeout_seconds=float(wall_timeout or DEFAULT_WALL_TIMEOUT),
            verifier_path=str(verifier.repl_path) if verifier is not None else None,
        )
        return dataclasses.replace(
            delivery,
            source=source,
            output_size=output_size,
            status=DeliveryStatus.REJECTED,
            reason=RejectReason.INVALID_ARTIFACT,
            detail=detail,
            report=report,
        )

    active_verifier = verifier or FreshReplVerifier(imports=delivery.imports)
    report = active_verifier.check(
        source,
        max_heartbeats=max_heartbeats,
        wall_timeout=wall_timeout,
    )
    updated = dataclasses.replace(
        delivery,
        source=source,
        output_size=output_size,
        metadata={**delivery.metadata, "verificationVariant": variant},
    )
    result = _delivery_from_report(updated, report)

    missing_text = "\n".join(message.data for message in report.messages)
    omitted_was_missing = (
        bool(omitted_context)
        and (
            bool(set(report.missing_symbols) & set(omitted_context))
            or any(name in missing_text for name in omitted_context)
        )
    )
    if (
        result.reason in (RejectReason.MISSING_DEPENDENCY, RejectReason.VERIFICATION_FAILED)
        and omitted_was_missing
    ):
        premise_report = dataclasses.replace(report, reason=RejectReason.MISSING_PREMISE)
        lean_detail = "; ".join(str(message) for message in report.messages[:3]) or "missing local premise"
        result = dataclasses.replace(
            result,
            reason=RejectReason.MISSING_PREMISE,
            report=premise_report,
            detail=f"one or more required local premises were omitted; {lean_detail}",
        )
    return result


export_delivery = export_proof
build_export = export_proof
verify = verify_delivery


def write_delivery_json(delivery: ProofDelivery, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(delivery.to_json() + "\n", encoding="utf-8")
    return target


def read_delivery_json(path: str | Path) -> ProofDelivery:
    return ProofDelivery.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def main(argv: Optional[Sequence[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Verify a serialized PyPantograph proof delivery")
    parser.add_argument("artifact", help="Path to a ProofDelivery JSON file")
    parser.add_argument("--repl-path", help="Override pantograph-repl executable path")
    parser.add_argument("--project-path", help="REPL working directory")
    parser.add_argument("--import", dest="imports", action="append", default=None, help="Initial Lean module (repeatable)")
    parser.add_argument("--rename", action="append", default=[], metavar="OLD=NEW", help="Consistent identifier rename")
    parser.add_argument("--omit", action="append", default=[], metavar="NAME", help="Omit a local premise binder")
    parser.add_argument("--context", action="store_true", help="Render the stored local-context form")
    parser.add_argument("--max-heartbeats", type=int, default=None)
    parser.add_argument("--timeout", type=float, default=DEFAULT_WALL_TIMEOUT)
    parser.add_argument("--max-output-size", type=int, default=None)
    parser.add_argument("--output", help="Write updated JSON receipt to this path")
    args = parser.parse_args(list(argv) if argv is not None else None)

    delivery = read_delivery_json(args.artifact)
    renames: dict[str, str] = {}
    for item in args.rename:
        old, new = item.split("=", 1)
        renames[old] = new
    verifier = FreshReplVerifier(
        repl_path=args.repl_path,
        project_path=args.project_path,
        imports=args.imports or delivery.imports,
        wall_timeout=args.timeout,
    )
    result = verify_delivery(
        delivery,
        verifier,
        renames=renames or None,
        omitted_context=args.omit or None,
        use_context=args.context,
        max_heartbeats=args.max_heartbeats,
        wall_timeout=args.timeout,
        max_output_size=args.max_output_size,
    )
    text = result.to_json()
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result.independently_verifiable else 1


if __name__ == "__main__":
    raise SystemExit(main())
