"""Kernel-certified joint feasibility for Lean exercise contexts.

A finished Lean proof can close a goal because its local assumptions are
inconsistent.  In that case the kernel still accepts the proof, but the
exercise has no legal input and the intended relation is never exercised.
This module separates three questions that must not be conflated:

1. Did the Lean kernel accept the original declaration?
2. Do all local premises have one joint assignment?
3. Which premise set, if any, carries a kernel-checked impossibility?

The default checker generates a small self-contained Lean certificate and
runs ``lean --json`` on it.  It never infers joint feasibility from checks of
individual premises and never treats a ``sorry``-containing candidate as a
complete proof.  Arithmetic impossibility certificates use ``omega`` and
therefore work when variables have only lower bounds and no enumerable upper
bound.

The kernel oracle is injectable, which makes the deterministic orchestration
unit-testable without starting Lean.  The public report is JSON-serializable
and retains the exact generated Lean source and kernel receipts.
"""

from __future__ import annotations

import ast
import hashlib
import json
import operator
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence


FEASIBLE = "reachable"
INFEASIBLE = "infeasible"
EMPTY = "empty"
UNKNOWN = "unknown"
ERROR = "error"


class ContextFeasibilityError(RuntimeError):
    """Raised when a context request cannot be normalized or executed."""


class KernelBudgetExceeded(ContextFeasibilityError):
    """Raised when the bounded kernel-call or wall-clock budget is exhausted."""


_LEAN_ERROR_RE = re.compile(r"(?m)^.*?:\d+:\d+:\s*error:")
_LEAN_SORRY_RE = re.compile(
    r"declaration uses\s+`?(?:sorry|admit)`?|\b(?:sorry|admit)\b", re.IGNORECASE
)
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class VariableSpec:
    """A bound Lean variable.

    ``type_name`` is inserted verbatim into generated binders.  The common
    numbered-bound exercise uses ``Nat``; no finite enumeration range is
    inferred from a lower bound.
    """

    name: str
    type_name: str = "Nat"

    def binder(self) -> str:
        return f"({self.name} : {self.type_name})"

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "type": self.type_name}


@dataclass(frozen=True)
class Premise:
    """One local proposition in an exercise context.

    ``expression`` is the Lean proposition used by the joint certificate.
    ``key`` is stable across reordering or textual refinement.  ``origin``
    records whether the premise came from the original local context, a
    refinement, a reordering, or a short auxiliary lemma.
    """

    expression: str
    key: str | None = None
    name: str | None = None
    origin: str = "local"
    source_lemma: str | None = None
    note: str | None = None

    def stable_key(self, index: int) -> str:
        return self.key or self.name or f"h{index}"

    def to_dict(self, index: int) -> dict[str, Any]:
        return {
            "index": index,
            "key": self.stable_key(index),
            "expression": self.expression,
            "name": self.name or self.stable_key(index),
            "origin": self.origin,
            "source_lemma": self.source_lemma,
            "note": self.note,
        }


@dataclass(frozen=True)
class OriginalDeclaration:
    """The original exercise declaration whose statement must remain fixed."""

    source: str
    name: str | None = None
    path: str | None = None
    sha256: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "sha256": self.sha256 or hashlib.sha256(self.source.encode("utf-8")).hexdigest(),
            "source": self.source,
        }


@dataclass
class KernelReceipt:
    """Raw result of one ``lean`` invocation."""

    command: list[str]
    cwd: str | None
    exit_code: int | None
    timed_out: bool
    elapsed_seconds: float
    output: str
    source_path: str | None = None
    diagnostics: list[dict[str, Any]] = field(default_factory=list)

    @property
    def completed(self) -> bool:
        return not self.timed_out and self.exit_code is not None

    @property
    def has_error(self) -> bool:
        if any(str(diagnostic.get("severity", "")).lower() == "error" for diagnostic in self.diagnostics):
            return True
        if self.exit_code not in (0, None):
            return True
        return bool(_LEAN_ERROR_RE.search(self.output))

    @property
    def has_sorry(self) -> bool:
        if any(diagnostic.get("kind") == "hasSorry" for diagnostic in self.diagnostics):
            return True
        if any("sorry" in str(diagnostic.get("data", "")).lower() for diagnostic in self.diagnostics):
            return True
        return bool(_LEAN_SORRY_RE.search(self.output))

    @property
    def kernel_accepted(self) -> bool:
        """True only for a complete, error-free, non-``sorry`` kernel run."""
        return self.completed and self.exit_code == 0 and not self.has_error and not self.has_sorry

    def to_dict(self, *, include_output: bool = True) -> dict[str, Any]:
        result: dict[str, Any] = {
            "command": self.command,
            "cwd": self.cwd,
            "exit_code": self.exit_code,
            "timed_out": self.timed_out,
            "elapsed_seconds": round(self.elapsed_seconds, 4),
            "kernel_accepted": self.kernel_accepted,
            "has_error": self.has_error,
            "has_sorry": self.has_sorry,
            "source_path": self.source_path,
            "diagnostics": self.diagnostics,
        }
        if include_output:
            result["output"] = self.output[-12000:]
        return result


@dataclass
class KernelCheck:
    """One generated certificate/check and its kernel receipt."""

    kind: str
    name: str
    source: str
    receipt: KernelReceipt
    path: str | None = None
    verified: bool = False

    def to_dict(self, *, include_source: bool = True, include_output: bool = True) -> dict[str, Any]:
        result = {
            "kind": self.kind,
            "name": self.name,
            "verified": self.verified,
            "path": self.path,
            "receipt": self.receipt.to_dict(include_output=include_output),
        }
        if include_source:
            result["lean_source"] = self.source
        return result


@dataclass(frozen=True)
class WitnessCertificate:
    """A concrete assignment checked by the Lean kernel."""

    values: dict[str, int]
    theorem_name: str
    lean_source: str
    receipt: KernelReceipt

    @property
    def verified(self) -> bool:
        return self.receipt.kernel_accepted

    def to_dict(self, *, include_source: bool = True) -> dict[str, Any]:
        return {
            "values": self.values,
            "theorem_name": self.theorem_name,
            "verified": self.verified,
            "receipt": self.receipt.to_dict(),
            **({"lean_source": self.lean_source} if include_source else {}),
        }


@dataclass(frozen=True)
class ConflictCertificate:
    """A kernel-checked impossibility statement for a premise group."""

    indices: tuple[int, ...]
    keys: tuple[str, ...]
    expressions: tuple[str, ...]
    theorem_name: str
    lean_source: str
    receipt: KernelReceipt
    minimal: bool = False

    @property
    def verified(self) -> bool:
        return self.receipt.kernel_accepted

    def to_dict(self, *, include_source: bool = True) -> dict[str, Any]:
        return {
            "indices": list(self.indices),
            "keys": list(self.keys),
            "expressions": list(self.expressions),
            "theorem_name": self.theorem_name,
            "minimal": self.minimal,
            "verified": self.verified,
            "receipt": self.receipt.to_dict(),
            **({"lean_source": self.lean_source} if include_source else {}),
        }


@dataclass(frozen=True)
class RemovalRecheck:
    """Result of removing one premise from a claimed conflict group."""

    removed_index: int
    removed_key: str
    remaining_indices: tuple[int, ...]
    feasible: bool
    witness: WitnessCertificate | None
    conflict: ConflictCertificate | None
    check: KernelCheck

    def to_dict(self, *, include_source: bool = True) -> dict[str, Any]:
        return {
            "removed_index": self.removed_index,
            "removed_key": self.removed_key,
            "remaining_indices": list(self.remaining_indices),
            "feasible": self.feasible,
            "witness": self.witness.to_dict(include_source=include_source) if self.witness else None,
            "conflict": self.conflict.to_dict(include_source=include_source) if self.conflict else None,
            "kernel_check": self.check.to_dict(include_source=include_source),
        }


@dataclass(frozen=True)
class IndividualCheck:
    """Kernel result for one premise considered by itself."""

    index: int
    key: str
    satisfiable: bool
    witness: WitnessCertificate | None
    conflict: ConflictCertificate | None
    check: KernelCheck

    def to_dict(self, *, include_source: bool = True) -> dict[str, Any]:
        return {
            "index": self.index,
            "key": self.key,
            "satisfiable": self.satisfiable,
            "witness": self.witness.to_dict(include_source=include_source) if self.witness else None,
            "conflict": self.conflict.to_dict(include_source=include_source) if self.conflict else None,
            "kernel_check": self.check.to_dict(include_source=include_source),
        }


@dataclass
class ContextFeasibilityReport:
    """Complete, replayable answer for one exercise context."""

    status: str
    feasible: bool | None
    context_id: str
    variables: list[VariableSpec]
    premises: list[Premise]
    elapsed_seconds: float
    kernel_calls: int
    budget: dict[str, Any]
    editor_action: dict[str, Any]
    checks: list[KernelCheck] = field(default_factory=list)
    original: OriginalDeclaration | None = None
    original_check: KernelCheck | None = None
    witness: WitnessCertificate | None = None
    conflict: ConflictCertificate | None = None
    removals: list[RemovalRecheck] = field(default_factory=list)
    individuals: list[IndividualCheck] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    state_dir: str | None = None
    retained_temp: bool = False

    @property
    def verified(self) -> bool:
        """Whether the reported feasibility conclusion has a kernel certificate."""
        if self.status == FEASIBLE:
            return self.witness is not None and self.witness.verified
        if self.status == INFEASIBLE:
            return self.conflict is not None and self.conflict.verified
        if self.status == EMPTY:
            return self.original_check is not None and self.original_check.verified
        return False

    def to_dict(self, *, include_source: bool = True, include_output: bool = True) -> dict[str, Any]:
        return {
            "status": self.status,
            "feasible": self.feasible,
            "verified": self.verified,
            "context_id": self.context_id,
            "variables": [variable.to_dict() for variable in self.variables],
            "premises": [premise.to_dict(index) for index, premise in enumerate(self.premises)],
            "elapsed_seconds": round(self.elapsed_seconds, 4),
            "kernel_calls": self.kernel_calls,
            "budget": self.budget,
            "editor_action": self.editor_action,
            "warnings": self.warnings,
            "state_dir": self.state_dir,
            "retained_temp": self.retained_temp,
            "original": self.original.to_dict() if self.original else None,
            "original_check": self.original_check.to_dict(
                include_source=include_source, include_output=include_output
            )
            if self.original_check
            else None,
            "witness": self.witness.to_dict(include_source=include_source) if self.witness else None,
            "conflict": self.conflict.to_dict(include_source=include_source) if self.conflict else None,
            "removals": [item.to_dict(include_source=include_source) for item in self.removals],
            "individuals": [item.to_dict(include_source=include_source) for item in self.individuals],
            "checks": [
                check.to_dict(include_source=include_source, include_output=include_output)
                for check in self.checks
            ],
        }

    def to_json(self, *, include_source: bool = True) -> str:
        return json.dumps(self.to_dict(include_source=include_source), ensure_ascii=False, indent=2)


@dataclass
class KernelBudget:
    """Deterministic call and wall-time guard for one analysis session."""

    timeout_seconds: float = 12.0
    max_calls: int = 24
    overall_seconds: float | None = 45.0
    used: int = 0
    started_at: float = field(default_factory=time.monotonic)

    def reserve(self) -> None:
        if self.used >= self.max_calls:
            raise KernelBudgetExceeded(
                f"kernel call budget exhausted: {self.used}/{self.max_calls}"
            )
        if self.overall_seconds is not None and time.monotonic() - self.started_at > self.overall_seconds:
            raise KernelBudgetExceeded(
                f"wall-time budget exhausted after {time.monotonic() - self.started_at:.1f}s"
            )
        self.used += 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "timeout_seconds": self.timeout_seconds,
            "max_calls": self.max_calls,
            "overall_seconds": self.overall_seconds,
            "used": self.used,
            "remaining_calls": max(0, self.max_calls - self.used),
        }


def parse_lean_json_output(output: str) -> list[dict[str, Any]]:
    """Parse Lean's ``--json`` diagnostic stream, ignoring non-JSON lines."""

    diagnostics: list[dict[str, Any]] = []
    for line in (output or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and "severity" in payload:
            diagnostics.append(payload)
    return diagnostics


class SubprocessKernel:
    """Run the native Lean kernel on generated files."""

    def __init__(
        self,
        executable: str | Sequence[str] = "lean",
        *,
        cwd: str | Path | None = None,
        timeout: float = 12.0,
        env: Mapping[str, str] | None = None,
        json_output: bool = True,
        lean_args: Sequence[str] = (),
    ) -> None:
        if isinstance(executable, str):
            self.command_prefix = [executable]
        else:
            self.command_prefix = list(executable)
        if not self.command_prefix:
            raise ContextFeasibilityError("Lean executable command must not be empty")
        self.cwd = str(cwd) if cwd is not None else None
        self.timeout = timeout
        self.env_override = dict(env or {})
        self.json_output = json_output
        self.lean_args = list(lean_args)

    def _environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        environment.update(self.env_override)
        environment["PYTHONUTF8"] = "1"
        return environment

    def _command_for(self, source_path: Path) -> list[str]:
        command = list(self.command_prefix)
        executable = command[0]
        if not any(separator in executable for separator in ("/", "\\")):
            resolved = shutil.which(executable, path=self._environment().get("PATH"))
            if resolved:
                command[0] = resolved
        command.extend(self.lean_args)
        if self.json_output:
            command.append("--json")
        command.append(str(source_path))
        return command

    def run_file(self, source_path: str | Path, *, timeout: float | None = None) -> KernelReceipt:
        path = Path(source_path)
        environment = self._environment()
        command = self._command_for(path)
        started = time.monotonic()
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            process = subprocess.run(
                command,
                cwd=self.cwd,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout if timeout is not None else self.timeout,
                creationflags=creation_flags,
            )
            output = f"{process.stdout or ''}\n{process.stderr or ''}".strip()
            exit_code = process.returncode
            timed_out = False
        except subprocess.TimeoutExpired as error:
            stdout = error.stdout
            stderr = error.stderr
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
            output = f"{stdout or ''}\n{stderr or ''}\nLean check timed out".strip()
            exit_code = None
            timed_out = True
        except OSError as error:
            output = f"Failed to launch Lean kernel: {error}"
            exit_code = None
            timed_out = False
        elapsed = time.monotonic() - started
        diagnostics = parse_lean_json_output(output) if self.json_output else []
        return KernelReceipt(
            command=[str(part) for part in command],
            cwd=self.cwd,
            exit_code=exit_code,
            timed_out=timed_out,
            elapsed_seconds=elapsed,
            output=output,
            source_path=str(path),
            diagnostics=diagnostics,
        )

    def version(self, *, timeout: float = 5.0) -> str | None:
        command = [*self.command_prefix, "--version"]
        executable = command[0]
        if not any(separator in executable for separator in ("/", "\\")):
            resolved = shutil.which(executable, path=self._environment().get("PATH"))
            if resolved:
                command[0] = resolved
        try:
            process = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=self._environment(),
                cwd=self.cwd,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return (process.stdout or process.stderr or "").strip().splitlines()[0] if (
            process.stdout or process.stderr
        ) else None


class KernelState:
    """Owned or caller-provided directory for generated Lean artifacts."""

    def __init__(
        self,
        root: str | Path | None = None,
        *,
        retain: bool = False,
        prefix: str = "lean-context-feasibility-",
    ) -> None:
        if root is None:
            self.path = Path(tempfile.gettempdir()) / f"{prefix}{uuid.uuid4().hex[:12]}"
            self.path.mkdir(parents=True, exist_ok=False)
            self._owned = True
        else:
            self.path = Path(root).resolve()
            self.path.mkdir(parents=True, exist_ok=True)
            self._owned = False
        self.retain = retain
        self.files: list[Path] = []

    def write_source(self, filename: str, source: str) -> Path:
        safe_filename = Path(filename).name
        path = self.path / safe_filename
        path.write_text(source, encoding="utf-8")
        self.files.append(path)
        return path

    def cleanup(self) -> None:
        if self._owned and not self.retain:
            shutil.rmtree(self.path, ignore_errors=True)


class LeanKernelSession:
    """Budgeted session that can confirm small lemmas in one state directory."""

    def __init__(
        self,
        kernel: SubprocessKernel | None = None,
        *,
        state: KernelState | None = None,
        workdir: str | Path | None = None,
        retain_temp: bool = False,
        timeout: float = 12.0,
        max_calls: int = 24,
        overall_seconds: float | None = 45.0,
    ) -> None:
        self.state = state or KernelState(workdir, retain=retain_temp)
        self.budget = KernelBudget(timeout, max_calls, overall_seconds)
        self.kernel = kernel or SubprocessKernel(cwd=self.state.path, timeout=timeout)
        self.checks: list[KernelCheck] = []

    def run_source(
        self,
        source: str,
        *,
        kind: str,
        name: str,
        timeout: float | None = None,
        filename: str | None = None,
    ) -> KernelCheck:
        self.budget.reserve()
        digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:10]
        if filename is None:
            filename = f"{self.budget.used:03d}_{_SAFE_NAME_RE.sub('_', kind)}_{digest}.lean"
        path = self.state.write_source(filename, source)
        receipt = self.kernel.run_file(path, timeout=timeout)
        check = KernelCheck(
            kind=kind,
            name=name,
            source=source,
            receipt=receipt,
            path=str(path),
            verified=receipt.kernel_accepted,
        )
        self.checks.append(check)
        return check

    def close(self) -> None:
        self.state.cleanup()

    def __enter__(self) -> "LeanKernelSession":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()


def normalize_variables(variables: Sequence[VariableSpec | str] | None) -> list[VariableSpec]:
    if variables is None:
        return []
    normalized: list[VariableSpec] = []
    for variable in variables:
        if isinstance(variable, VariableSpec):
            normalized.append(variable)
        elif isinstance(variable, str):
            name, _, type_name = variable.partition(":")
            normalized.append(VariableSpec(name.strip(), type_name.strip() or "Nat"))
        else:
            raise ContextFeasibilityError(f"Unsupported variable specification: {variable!r}")
    names = [variable.name for variable in normalized]
    if len(names) != len(set(names)):
        raise ContextFeasibilityError(f"Duplicate Lean variable names: {names}")
    return normalized


def normalize_premises(premises: Sequence[Premise | str]) -> list[Premise]:
    normalized: list[Premise] = []
    for premise in premises:
        if isinstance(premise, Premise):
            normalized.append(premise)
        elif isinstance(premise, str):
            if not premise.strip():
                raise ContextFeasibilityError("Premise expressions must not be empty")
            normalized.append(Premise(expression=premise.strip()))
        else:
            raise ContextFeasibilityError(f"Unsupported premise specification: {premise!r}")
    return normalized


def normalize_original(original: OriginalDeclaration | str | None) -> OriginalDeclaration | None:
    if original is None or isinstance(original, OriginalDeclaration):
        return original
    if isinstance(original, str):
        if not original.strip():
            return None
        return OriginalDeclaration(source=original.strip())
    raise ContextFeasibilityError(f"Unsupported original declaration: {original!r}")


def context_identifier(variables: Sequence[VariableSpec], premises: Sequence[Premise]) -> str:
    payload = json.dumps(
        {
            "variables": [variable.to_dict() for variable in variables],
            "premises": [premise.to_dict(index) for index, premise in enumerate(premises)],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _conjunction(expressions: Sequence[str]) -> str:
    if not expressions:
        return "True"
    if len(expressions) == 1:
        return f"({expressions[0]})"
    return " ∧ ".join(f"({expression})" for expression in expressions)


def _exists_prefix(variables: Sequence[VariableSpec]) -> str:
    return " ".join(variable.binder() for variable in variables)


def render_context_header(
    *,
    context_id: str,
    imports: Sequence[str] = (),
    preamble: str = "",
    auxiliary_declarations: Sequence[str] = (),
    original: OriginalDeclaration | None = None,
) -> str:
    lines = [
        "-- Generated by leanclient.context_feasibility",
        f"-- context_id: {context_id}",
    ]
    for imported in imports:
        text = imported.strip()
        lines.append(text if text.startswith("import ") else f"import {text}")
    if preamble.strip():
        lines.append(preamble.strip())
    for declaration in auxiliary_declarations:
        if declaration.strip():
            lines.append(declaration.strip())
    if original is not None and original.source.strip():
        lines.append("-- Original declaration retained unchanged for identity correspondence")
        lines.append(original.source.strip())
    return "\n".join(lines)


def render_conflict_source(
    variables: Sequence[VariableSpec],
    premises: Sequence[Premise],
    indices: Sequence[int],
    *,
    theorem_name: str,
    context_id: str,
    imports: Sequence[str] = (),
    preamble: str = "",
    auxiliary_declarations: Sequence[str] = (),
    original: OriginalDeclaration | None = None,
    tactic: str = "omega",
) -> str:
    selected = [premises[index] for index in indices]
    header = render_context_header(
        context_id=context_id,
        imports=imports,
        preamble=preamble,
        auxiliary_declarations=auxiliary_declarations,
        original=original,
    )
    comments = ["-- Premise group:"]
    for position, index in enumerate(indices):
        premise = premises[index]
        provenance = premise.origin
        if premise.source_lemma:
            provenance += f" via {premise.source_lemma}"
        comments.append(
            f"--   [{index}] {premise.stable_key(index)} ({provenance}): {premise.expression}"
        )
    pattern_parts = [variable.name for variable in variables]
    pattern_parts.extend(f"ctx_h_{index}" for index in indices)
    theorem = f"""
{chr(10).join(comments)}
theorem {theorem_name} : ¬ ∃ {_exists_prefix(variables)}, {_conjunction([p.expression for p in selected])} := by
  rintro ⟨{', '.join(pattern_parts)}⟩
  {tactic}
"""
    return f"{header}\n\n{theorem}".rstrip() + "\n"


def render_witness_source(
    variables: Sequence[VariableSpec],
    premises: Sequence[Premise],
    indices: Sequence[int],
    values: Mapping[str, int],
    *,
    theorem_name: str,
    context_id: str,
    imports: Sequence[str] = (),
    preamble: str = "",
    auxiliary_declarations: Sequence[str] = (),
    original: OriginalDeclaration | None = None,
    proof_tactic: str = "omega",
) -> str:
    selected = [premises[index] for index in indices]
    header = render_context_header(
        context_id=context_id,
        imports=imports,
        preamble=preamble,
        auxiliary_declarations=auxiliary_declarations,
        original=original,
    )
    value_terms = [str(int(values[variable.name])) for variable in variables]
    if selected:
        value_terms.extend(f"(by {proof_tactic})" for _ in selected)
    else:
        value_terms.append("True.intro")
    constructor_args = ", ".join(value_terms)
    comments = ["-- Kernel-checked concrete witness:"]
    for variable in variables:
        comments.append(f"--   {variable.name} := {int(values[variable.name])}")
    for index in indices:
        premise = premises[index]
        comments.append(f"--   [{index}] {premise.stable_key(index)}: {premise.expression}")
    theorem = f"""
{chr(10).join(comments)}
theorem {theorem_name} : ∃ {_exists_prefix(variables)}, {_conjunction([p.expression for p in selected])} := by
  exact ⟨{constructor_args}⟩
"""
    return f"{header}\n\n{theorem}".rstrip() + "\n"


def render_declaration_source(
    source: str,
    *,
    imports: Sequence[str] = (),
    preamble: str = "",
    auxiliary_declarations: Sequence[str] = (),
) -> str:
    header = render_context_header(
        context_id="declaration-check",
        imports=imports,
        preamble=preamble,
        auxiliary_declarations=auxiliary_declarations,
    )
    return f"{header}\n\n-- Candidate/original declaration\n{source.strip()}\n"


_ALLOWED_AST_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Constant,
    ast.Name,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.USub,
    ast.UAdd,
)
_BIN_OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}
_UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def evaluate_arithmetic_text(text: str, names: Mapping[str, int] | None = None) -> int:
    """Evaluate a restricted numeric Lean expression used in bound hints."""

    tree = ast.parse(str(text).strip(), mode="eval")

    def evaluate(node: ast.AST) -> int:
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.Name):
            if names is not None and node.id in names:
                return int(names[node.id])
            raise ValueError(f"Unknown numeric name: {node.id}")
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, tuple(_UNARY_OPERATORS)):
            return _UNARY_OPERATORS[type(node.op)](evaluate(node.operand))
        if isinstance(node, ast.BinOp) and isinstance(node.op, tuple(_BIN_OPERATORS)):
            return _BIN_OPERATORS[type(node.op)](evaluate(node.left), evaluate(node.right))
        raise ValueError(f"Unsupported arithmetic expression: {ast.dump(node)}")

    if not isinstance(tree, _ALLOWED_AST_NODES):
        raise ValueError("Invalid arithmetic expression")
    return evaluate(tree)


_UNICODE_OPERATORS = {
    "≥": ">=",
    "≤": "<=",
    "→": "->",
    "∧": "and",
    "∨": "or",
    "≠": "!=",
}


def _ascii_comparison(expression: str) -> str:
    text = expression.strip()
    for unicode_operator, ascii_operator in _UNICODE_OPERATORS.items():
        text = text.replace(unicode_operator, ascii_operator)
    return text


def suggest_numeric_witness(
    variables: Sequence[VariableSpec],
    premises: Sequence[Premise | str],
) -> dict[str, int]:
    """Propose a simple lower-bound witness for linear number-bound contexts.

    The proposal is only a candidate.  The caller always submits it to the
    Lean kernel; this function never claims feasibility by itself.  It uses
    explicit lower/equality constraints rather than enumerating an upper
    range, so a variable with only ``x ≥ 3`` receives ``x = 3``.
    """

    values: dict[str, int] = {}
    lower: dict[str, int] = {
        variable.name: 0
        for variable in variables
        if variable.type_name.strip() == "Nat"
    }
    exact: dict[str, int] = {}
    variable_names = {variable.name for variable in variables}

    for raw_premise in premises:
        expression = raw_premise.expression if isinstance(raw_premise, Premise) else raw_premise
        try:
            tree = ast.parse(_ascii_comparison(expression), mode="eval")
            comparison = tree.body
            if not isinstance(comparison, ast.Compare) or len(comparison.ops) != 1:
                continue
            operation = comparison.ops[0]
            left = comparison.left
            right = comparison.comparators[0]

            def bound_from_side(variable_node: ast.AST, bound_node: ast.AST, orientation: str) -> None:
                if not isinstance(variable_node, ast.Name) or variable_node.id not in variable_names:
                    return
                try:
                    bound_value = evaluate_arithmetic_text(ast.unparse(bound_node))
                except (ValueError, SyntaxError):
                    return
                name = variable_node.id
                if isinstance(operation, ast.Eq):
                    exact[name] = bound_value
                elif orientation == "normal":
                    if isinstance(operation, ast.GtE):
                        current = lower.get(name)
                        lower[name] = bound_value if current is None else max(current, bound_value)
                    elif isinstance(operation, ast.Gt):
                        candidate = bound_value + 1
                        current = lower.get(name)
                        lower[name] = candidate if current is None else max(current, candidate)
                else:
                    if isinstance(operation, ast.LtE):
                        current = lower.get(name)
                        lower[name] = bound_value if current is None else max(current, bound_value)
                    elif isinstance(operation, ast.Lt):
                        candidate = bound_value + 1
                        current = lower.get(name)
                        lower[name] = candidate if current is None else max(current, candidate)

            if isinstance(left, ast.Name):
                bound_from_side(left, right, "normal")
            elif isinstance(right, ast.Name):
                bound_from_side(right, left, "reversed")
        except (SyntaxError, ValueError):
            continue

    for variable in variables:
        values[variable.name] = exact.get(variable.name, lower.get(variable.name, 0))
    return values


def coerce_witness(
    witness: Mapping[str, int] | Sequence[int] | None,
    variables: Sequence[VariableSpec],
    premises: Sequence[Premise],
) -> dict[str, int]:
    if witness is None:
        return suggest_numeric_witness(variables, premises)
    if isinstance(witness, Mapping):
        values = suggest_numeric_witness(variables, premises)
        for name, value in witness.items():
            if name not in {variable.name for variable in variables}:
                raise ContextFeasibilityError(f"Witness names unknown variable: {name}")
            values[name] = int(value)
        return values
    values_sequence = list(witness)
    if len(values_sequence) != len(variables):
        raise ContextFeasibilityError(
            f"Witness sequence has {len(values_sequence)} values for {len(variables)} variables"
        )
    return {variable.name: int(value) for variable, value in zip(variables, values_sequence)}


def _editor_action(status: str, reason: str) -> dict[str, str]:
    kinds = {
        FEASIBLE: "continuable_verified_context",
        INFEASIBLE: "conflict_certificate",
        EMPTY: "empty_context",
        UNKNOWN: "kernel_check_needed",
        ERROR: "check_error",
    }
    return {
        "handoff": "editor",
        "kind": kinds.get(status, "ordinary_step"),
        "message": reason,
    }


def classify_editor_handoff(
    *,
    report: ContextFeasibilityReport | None = None,
    candidate: KernelCheck | None = None,
    goal: str | None = None,
) -> dict[str, Any]:
    """Classify what the editor should do with a step or context result.

    The checker never turns an intermediate candidate into an accepted proof.
    Empty contexts and ordinary open goals remain editor work; a verified
    conflict or reachability certificate is presented as evidence.
    """

    if candidate is not None:
        if candidate.verified:
            return {
                "handoff": "editor",
                "kind": "complete_kernel_certificate",
                "accepted": True,
                "message": "The complete Lean source passed the kernel without errors or sorry/admit.",
            }
        receipt = candidate.receipt
        if receipt.timed_out:
            kind = "check_timeout"
            message = "The kernel check exceeded its budget; the candidate remains unverified."
        elif receipt.has_sorry:
            kind = "incomplete_candidate"
            message = "The candidate contains sorry/admit or an incomplete declaration; it cannot be a finished proof."
        elif receipt.has_error:
            kind = "proof_error"
            message = "The Lean kernel rejected the candidate; return the diagnostic to the editor."
        else:
            kind = "unverified_candidate"
            message = "The candidate did not receive a complete kernel acceptance signal."
        return {"handoff": "editor", "kind": kind, "accepted": False, "message": message}

    if report is not None:
        action = dict(report.editor_action)
        action["accepted"] = report.verified
        return action

    if goal is not None:
        normalized_goal = goal.strip()
        if not normalized_goal:
            return {
                "handoff": "editor",
                "kind": "empty_context",
                "accepted": False,
                "message": "The editor has an empty goal/context and should continue ordinary editing.",
            }
        if "no goals" in normalized_goal.lower():
            return {
                "handoff": "editor",
                "kind": "closed_goal",
                "accepted": True,
                "message": "The reported goal state contains no remaining goals.",
            }
        if "⊢" in normalized_goal:
            return {
                "handoff": "editor",
                "kind": "ordinary_step",
                "accepted": False,
                "message": "An open proof step remains; the editor can continue the ordinary tactic/step.",
            }

    return {
        "handoff": "editor",
        "kind": "ordinary_step",
        "accepted": False,
        "message": "No certified context or complete candidate is available; hand the step to the editor.",
    }


def verify_lean_source(
    source: str,
    *,
    kernel: SubprocessKernel | None = None,
    timeout: float = 12.0,
    workdir: str | Path | None = None,
    retain_temp: bool = False,
) -> KernelCheck:
    """Run one complete Lean source and reject sorry/intermediate candidates."""

    session = LeanKernelSession(
        kernel=kernel,
        workdir=workdir,
        retain_temp=retain_temp,
        timeout=timeout,
        max_calls=1,
        overall_seconds=None,
    )
    try:
        return session.run_source(source, kind="declaration", name="lean-source", timeout=timeout)
    finally:
        session.close()


def check_individual_premises(
    premises: Sequence[Premise],
    variables: Sequence[VariableSpec],
    session: LeanKernelSession,
    *,
    timeout: float | None = None,
    witness_overrides: Mapping[int, Mapping[str, int]] | None = None,
    context_id: str | None = None,
    **certificate_kwargs: Any,
) -> list[IndividualCheck]:
    """Kernel-check each premise alone; results are diagnostic only."""

    cid = context_id or context_identifier(variables, premises)
    results: list[IndividualCheck] = []
    for index, premise in enumerate(premises):
        values = coerce_witness(
            (witness_overrides or {}).get(index), variables, [premise]
        )
        witness_name = f"individual_witness_{cid}_{index}"
        source = render_witness_source(
            variables,
            premises,
            [index],
            values,
            theorem_name=witness_name,
            context_id=f"{cid}_individual_{index}",
            **certificate_kwargs,
        )
        check = session.run_source(
            source, kind="individual_witness", name=f"individual:{premise.stable_key(index)}", timeout=timeout
        )
        witness = None
        conflict = None
        if check.verified:
            witness = WitnessCertificate(values, witness_name, source, check.receipt)
            results.append(
                IndividualCheck(index, premise.stable_key(index), True, witness, None, check)
            )
            continue

        conflict_name = f"individual_conflict_{cid}_{index}"
        conflict_source = render_conflict_source(
            variables,
            premises,
            [index],
            theorem_name=conflict_name,
            context_id=f"{cid}_individual_conflict_{index}",
            **certificate_kwargs,
        )
        conflict_check = session.run_source(
            conflict_source,
            kind="individual_conflict",
            name=f"individual-conflict:{premise.stable_key(index)}",
            timeout=timeout,
        )
        if conflict_check.verified:
            conflict = ConflictCertificate(
                (index,),
                (premise.stable_key(index),),
                (premise.expression,),
                conflict_name,
                conflict_source,
                conflict_check.receipt,
                minimal=True,
            )
            results.append(
                IndividualCheck(index, premise.stable_key(index), False, None, conflict, conflict_check)
            )
        else:
            results.append(
                IndividualCheck(index, premise.stable_key(index), False, None, None, check)
            )
    return results


def check_context_feasibility(
    premises: Sequence[Premise | str],
    *,
    variables: Sequence[VariableSpec | str] | None = None,
    witness: Mapping[str, int] | Sequence[int] | None = None,
    original_declaration: OriginalDeclaration | str | None = None,
    imports: Sequence[str] = (),
    preamble: str = "",
    auxiliary_declarations: Sequence[str] = (),
    name: str = "context",
    session: LeanKernelSession | None = None,
    kernel: SubprocessKernel | None = None,
    timeout: float = 12.0,
    max_kernel_calls: int = 24,
    overall_seconds: float | None = 45.0,
    workdir: str | Path | None = None,
    retain_temp: bool = False,
    check_original: bool = True,
    check_individuals: bool = False,
    recheck_removals: bool = True,
    witness_finder: Callable[[Sequence[VariableSpec], Sequence[Premise]], Mapping[str, int]] | None = None,
) -> ContextFeasibilityReport:
    """Check whether all premises have one joint Lean-checked assignment.

    The returned report always contains the exact generated certificates and
    kernel receipts.  ``status`` is one of ``reachable``, ``infeasible``,
    ``empty`` or ``unknown``; ``verified`` is true only when the corresponding
    certificate passed the native kernel without errors or ``sorry``.
    """

    started = time.monotonic()
    normalized_variables = normalize_variables(variables)
    normalized_premises = normalize_premises(premises)
    original = normalize_original(original_declaration)
    context_id = context_identifier(normalized_variables, normalized_premises)
    certificate_kwargs: dict[str, Any] = {
        "imports": imports,
        "preamble": preamble,
        "auxiliary_declarations": auxiliary_declarations,
        "original": original,
    }

    if not normalized_premises:
        editor_action = _editor_action(
            EMPTY,
            "No local premises were supplied; the editor should handle the empty context.",
        )
        report = ContextFeasibilityReport(
            status=EMPTY,
            feasible=None,
            context_id=context_id,
            variables=normalized_variables,
            premises=normalized_premises,
            elapsed_seconds=time.monotonic() - started,
            kernel_calls=0,
            budget=KernelBudget(timeout, max_kernel_calls, overall_seconds).to_dict(),
            editor_action=editor_action,
            original=original,
            warnings=["Empty premise context is not a joint feasibility certificate."],
            state_dir=str(workdir) if workdir else None,
            retained_temp=retain_temp,
        )
        return report

    owns_session = session is None
    active_session = session or LeanKernelSession(
        kernel=kernel,
        workdir=workdir,
        retain_temp=retain_temp,
        timeout=timeout,
        max_calls=max_kernel_calls,
        overall_seconds=overall_seconds,
    )
    warnings: list[str] = []
    original_check: KernelCheck | None = None
    checks_started = len(active_session.checks)
    calls_started = active_session.budget.used
    try:
        if check_original and original is not None and original.source.strip():
            original_source = render_declaration_source(
                original.source,
                imports=imports,
                preamble=preamble,
                auxiliary_declarations=auxiliary_declarations,
            )
            original_check = active_session.run_source(
                original_source,
                kind="original_declaration",
                name=original.name or "original-declaration",
                timeout=timeout,
            )
            if not original_check.verified:
                warnings.append(
                    "Original declaration did not pass a complete kernel check; "
                    "context certificates still identify the premise semantics."
                )

        all_indices = tuple(range(len(normalized_premises)))
        conflict_name = f"conflict_{context_id}_all"
        conflict_source = render_conflict_source(
            normalized_variables,
            normalized_premises,
            all_indices,
            theorem_name=conflict_name,
            context_id=context_id,
            **certificate_kwargs,
        )
        conflict_check = active_session.run_source(
            conflict_source,
            kind="joint_conflict",
            name=f"{name}:all-premises-conflict",
            timeout=timeout,
        )

        conflict: ConflictCertificate | None = None
        witness: WitnessCertificate | None = None
        removals: list[RemovalRecheck] = []
        individuals: list[IndividualCheck] = []
        status = UNKNOWN
        feasible: bool | None = None
        editor_action = _editor_action(UNKNOWN, "Kernel result is not yet a complete feasibility certificate.")

        if conflict_check.verified:
            conflict = ConflictCertificate(
                indices=all_indices,
                keys=tuple(p.stable_key(i) for i, p in enumerate(normalized_premises)),
                expressions=tuple(p.expression for p in normalized_premises),
                theorem_name=conflict_name,
                lean_source=conflict_source,
                receipt=conflict_check.receipt,
                minimal=False,
            )
            status = INFEASIBLE
            feasible = False
            editor_action = _editor_action(
                INFEASIBLE,
                "All premises together have no legal input; the generated omega certificate was accepted by the kernel.",
            )

            if recheck_removals:
                for removed_index, premise in enumerate(normalized_premises):
                    remaining = tuple(i for i in all_indices if i != removed_index)
                    try:
                        removal_values = coerce_witness(
                            None, normalized_variables, [normalized_premises[i] for i in remaining]
                        )
                        if witness_finder is not None:
                            removal_values.update(
                                witness_finder(
                                    normalized_variables,
                                    [normalized_premises[i] for i in remaining],
                                )
                            )
                        removal_witness_name = f"removal_witness_{context_id}_{removed_index}"
                        removal_source = render_witness_source(
                            normalized_variables,
                            normalized_premises,
                            remaining,
                            removal_values,
                            theorem_name=removal_witness_name,
                            context_id=f"{context_id}_removal_{removed_index}",
                            **certificate_kwargs,
                        )
                        removal_check = active_session.run_source(
                            removal_source,
                            kind="removal_witness",
                            name=f"remove:{premise.stable_key(removed_index)}",
                            timeout=timeout,
                        )
                        removal_witness = (
                            WitnessCertificate(
                                removal_values,
                                removal_witness_name,
                                removal_source,
                                removal_check.receipt,
                            )
                            if removal_check.verified
                            else None
                        )
                        removal_conflict = None
                        if removal_witness is None:
                            removal_conflict_name = f"removal_conflict_{context_id}_{removed_index}"
                            removal_conflict_source = render_conflict_source(
                                normalized_variables,
                                normalized_premises,
                                remaining,
                                theorem_name=removal_conflict_name,
                                context_id=f"{context_id}_removal_conflict_{removed_index}",
                                **certificate_kwargs,
                            )
                            removal_conflict_check = active_session.run_source(
                                removal_conflict_source,
                                kind="removal_conflict",
                                name=f"remove:{premise.stable_key(removed_index)}:conflict",
                                timeout=timeout,
                            )
                            if removal_conflict_check.verified:
                                removal_conflict = ConflictCertificate(
                                    remaining,
                                    tuple(normalized_premises[i].stable_key(i) for i in remaining),
                                    tuple(normalized_premises[i].expression for i in remaining),
                                    removal_conflict_name,
                                    removal_conflict_source,
                                    removal_conflict_check.receipt,
                                    minimal=False,
                                )
                        removals.append(
                            RemovalRecheck(
                                removed_index=removed_index,
                                removed_key=premise.stable_key(removed_index),
                                remaining_indices=remaining,
                                feasible=removal_witness is not None,
                                witness=removal_witness,
                                conflict=removal_conflict,
                                check=removal_check,
                            )
                        )
                    except KernelBudgetExceeded as budget_error:
                        warnings.append(str(budget_error))
                        break

                if removals and all(item.feasible for item in removals) and len(removals) == len(normalized_premises):
                    conflict = ConflictCertificate(
                        conflict.indices,
                        conflict.keys,
                        conflict.expressions,
                        conflict.theorem_name,
                        conflict.lean_source,
                        conflict.receipt,
                        minimal=True,
                    )

        else:
            try:
                if witness_finder is not None and witness is None:
                    candidate_values = dict(
                        witness_finder(normalized_variables, normalized_premises)
                    )
                else:
                    candidate_values = coerce_witness(witness, normalized_variables, normalized_premises)
                witness_name = f"witness_{context_id}"
                witness_source = render_witness_source(
                    normalized_variables,
                    normalized_premises,
                    all_indices,
                    candidate_values,
                    theorem_name=witness_name,
                    context_id=context_id,
                    **certificate_kwargs,
                )
                witness_check = active_session.run_source(
                    witness_source,
                    kind="joint_witness",
                    name=f"{name}:joint-witness",
                    timeout=timeout,
                )
                if witness_check.verified:
                    witness = WitnessCertificate(candidate_values, witness_name, witness_source, witness_check.receipt)
                    status = FEASIBLE
                    feasible = True
                    editor_action = _editor_action(
                        FEASIBLE,
                        "A concrete assignment passed the same Lean kernel in the generated certificate.",
                    )
                else:
                    warnings.append(
                        "Joint conflict certificate was not accepted and no supplied/proposed witness passed the kernel."
                    )
                    editor_action = _editor_action(
                        UNKNOWN,
                        "The context is not certified as reachable or infeasible within the selected checks.",
                    )
            except KernelBudgetExceeded as budget_error:
                warnings.append(str(budget_error))
            except ContextFeasibilityError as error:
                warnings.append(str(error))

        if check_individuals:
            try:
                individuals = check_individual_premises(
                    normalized_premises,
                    normalized_variables,
                    active_session,
                    timeout=timeout,
                    context_id=context_id,
                    **certificate_kwargs,
                )
            except KernelBudgetExceeded as budget_error:
                warnings.append(str(budget_error))

        if status == UNKNOWN and conflict_check.receipt.timed_out:
            status = ERROR
            editor_action = _editor_action(ERROR, "Lean kernel check timed out under the configured budget.")

        report_calls = active_session.budget.used - calls_started
        budget_info = active_session.budget.to_dict()
        budget_info["report_used"] = report_calls
        report = ContextFeasibilityReport(
            status=status,
            feasible=feasible,
            context_id=context_id,
            variables=normalized_variables,
            premises=normalized_premises,
            elapsed_seconds=time.monotonic() - started,
            kernel_calls=report_calls,
            budget=budget_info,
            editor_action=editor_action,
            checks=list(active_session.checks[checks_started:]),
            original=original,
            original_check=original_check,
            witness=witness,
            conflict=conflict,
            removals=removals,
            individuals=individuals,
            warnings=warnings,
            state_dir=str(active_session.state.path),
            retained_temp=retain_temp or not active_session.state._owned,
        )
        return report
    finally:
        if owns_session:
            active_session.close()


def number_bound_premises(
    *,
    upper: int = 5,
    lower_x: int = 3,
    lower_y: int = 4,
) -> list[Premise]:
    """Return the canonical three-premise number-bound exercise."""

    return [
        Premise(
            expression=f"x + y < {upper}",
            key="h_sum_upper",
            name="h1",
            origin="local",
            note="Upper bound on the numbered sum; widened from 5 to 10 in the compatible copy.",
        ),
        Premise(
            expression=f"x ≥ {lower_x}",
            key="h_x_lower",
            name="h2",
            origin="local",
            note="Only a lower bound is given; no enumerable x upper bound is assumed.",
        ),
        Premise(
            expression=f"y ≥ {lower_y}",
            key="h_y_lower",
            name="h3",
            origin="local",
            note="Only a lower bound is given; no enumerable y upper bound is assumed.",
        ),
    ]


def canonical_number_bound_report(
    *,
    variant: str = "conflicting",
    session: LeanKernelSession | None = None,
    kernel: SubprocessKernel | None = None,
    check_individuals: bool = True,
    retain_temp: bool = False,
    workdir: str | Path | None = None,
    **kwargs: Any,
) -> ContextFeasibilityReport:
    """Run the story's conflicting (``upper=5``) or compatible (``upper=10``) case."""

    if variant in ("conflicting", "inconsistent", "first"):
        upper = 5
        expected_witness = {"x": 3, "y": 4}
    elif variant in ("compatible", "reachable", "second", "widened"):
        upper = 10
        expected_witness = {"x": 3, "y": 4}
    else:
        raise ContextFeasibilityError(f"Unknown canonical variant: {variant!r}")

    premises = number_bound_premises(upper=upper)
    original_source = f"""theorem recorded (x y : Nat) (h1 : x + y < {upper})
    (h2 : x ≥ 3) (h3 : y ≥ 4) : {'x = 0' if upper == 5 else 'x + y ≥ 7'} := by
  omega
"""
    return check_context_feasibility(
        premises,
        variables=[VariableSpec("x"), VariableSpec("y")],
        witness=expected_witness if upper == 10 else None,
        original_declaration=OriginalDeclaration(
            source=original_source,
            name="recorded",
            path="examples/context_feasibility/NumberBounds.lean",
        ),
        session=session,
        kernel=kernel,
        check_individuals=check_individuals,
        retain_temp=retain_temp,
        workdir=workdir,
        **kwargs,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Command-line entry point used by the bundled scenario and smoke checks."""

    import argparse

    parser = argparse.ArgumentParser(description="Certify joint feasibility of Lean number-bound contexts.")
    parser.add_argument(
        "variant",
        nargs="?",
        choices=("both", "conflicting", "compatible"),
        default="both",
        help="Canonical story variant to check (default: both).",
    )
    parser.add_argument("--keep-temp", action="store_true", help="Retain generated Lean artifacts.")
    parser.add_argument("--workdir", default=None, help="Directory for generated Lean files.")
    parser.add_argument("--no-individual", action="store_true", help="Skip per-premise diagnostic checks.")
    parser.add_argument("--compact", action="store_true", help="Omit generated Lean source from JSON.")
    args = parser.parse_args(argv)

    variants = ("conflicting", "compatible") if args.variant == "both" else (args.variant,)
    reports = []
    exit_code = 0
    with LeanKernelSession(
        workdir=args.workdir,
        retain_temp=args.keep_temp,
        max_calls=64,
        overall_seconds=120.0,
    ) as session:
        for variant in variants:
            report = canonical_number_bound_report(
                variant=variant,
                session=session,
                check_individuals=not args.no_individual,
                **({"retain_temp": True} if args.keep_temp else {}),
            )
            reports.append(report.to_dict(include_source=not args.compact))
            expected = INFEASIBLE if variant == "conflicting" else FEASIBLE
            if report.status != expected or not report.verified:
                exit_code = 1
    print(json.dumps({"cases": reports}, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
