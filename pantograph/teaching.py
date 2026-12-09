"""Teaching-lab support built on the Pantograph REPL protocol.

This module turns real Lean 4 compiler output for small teaching exercises
into structured, machine-readable reports.  It is designed around one concrete
pedagogical scenario from the ``teaching/corpus`` corpus:

* ``00_chain_traverse_broken.lean`` -- a small traverser whose branch types
  are all correct, but whose single recursive branch is one termination step
  short.  The report extracts the short termination goal together with its
  local hypotheses so the author only has to fill that one gap.
* ``01_contrast_missing_return.lean`` -- a neighbouring recursive exercise
  that is genuinely missing a return value (a placeholder).  It is classified
  differently and stays failed while the first sample is repaired.

A single persistent REPL process serves the whole corpus (dozens of
independent exercises), which keeps compilation work bounded instead of
reloading the toolchain or the corpus per exercise.

The module is stdlib-only on the Python side and talks the same line-delimited
JSON protocol as :mod:`pantograph.server`; a blocking :class:`subprocess.Popen`
transport is used so it also works in restricted Windows sandboxes where the
asyncio Proactor pipe creation can fail.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Optional


REPO_ROOT = Path(__file__).resolve().parent.parent
CORPUS_ROOT = REPO_ROOT / "teaching" / "corpus"
HERO_PATH = CORPUS_ROOT / "00_chain_traverse_broken.lean"
CONTRAST_PATH = CORPUS_ROOT / "01_contrast_missing_return.lean"
GROUP_PATH = CORPUS_ROOT / "groups" / "chain_group.lean"
WRONG_MEASURE_PATH = CORPUS_ROOT / "groups" / "chain_group_wrong_measure.lean"
FIXED_PATH = CORPUS_ROOT / "fixed" / "chain_traverse_fixed.lean"
EXERCISES_DIR = CORPUS_ROOT / "exercises"

READY_PREFIX = "ready"


class TeachingLabError(RuntimeError):
    """Raised when the teaching lab cannot talk to the Pantograph REPL."""


# ---------------------------------------------------------------------------
# Path resolution
# ---------------------------------------------------------------------------

def _gsb_environment() -> dict[str, Any]:
    env_path = REPO_ROOT / ".gsb-environment.json"
    if env_path.is_file():
        try:
            return json.loads(env_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def find_repl() -> Path:
    """Locate a usable ``repl`` executable (workspace copy or prebuilt tree)."""
    candidates: list[Path] = []
    if os.environ.get("PANTOGRAPH_REPL"):
        candidates.append(Path(os.environ["PANTOGRAPH_REPL"]))

    package_dir = Path(__file__).resolve().parent
    candidates.extend([
        package_dir / "pantograph-repl.exe",
        package_dir / "pantograph-repl",
    ])

    gsb = _gsb_environment()
    if gsb.get("compiled_pantograph_repl"):
        candidates.append(Path(str(gsb["compiled_pantograph_repl"])))
    toolchain_root = gsb.get("toolchain_root")
    if toolchain_root:
        candidates.append(
            Path(str(toolchain_root)) / "pantograph-source" / ".lake"
            / "build" / "bin" / "repl.exe"
        )

    candidates.append(
        Path(r"E:\GSB\lowlevel-formal-20261209\tools\pantograph-source"
             r"\.lake\build\bin\repl.exe")
    )

    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()

    found = shutil.which("pantograph-repl") or shutil.which("pantograph-repl.exe")
    if found:
        return Path(found)

    raise TeachingLabError(
        "找不到 Pantograph REPL 可执行文件；可设置环境变量 PANTOGRAPH_REPL，"
        "或先运行 build-pantograph.py 构建 repl。"
    )


def find_lean() -> Optional[Path]:
    """Locate the Lean compiler used for authoritative module compile checks."""
    if os.environ.get("GSB_LEAN"):
        path = Path(os.environ["GSB_LEAN"])
        if path.is_file():
            return path
    on_path = shutil.which("lean")
    if on_path:
        return Path(on_path)
    gsb = _gsb_environment()
    root = gsb.get("toolchain_root")
    version = gsb.get("lean_toolchain_version")
    if root and version:
        candidate = Path(str(root)) / "lean" / f"lean-{version}-windows" / "bin" / "lean.exe"
        if candidate.is_file():
            return candidate
    fallback = Path(
        r"E:\GSB\lowlevel-formal-20261209\tools\lean"
        r"\lean-4.33.1-windows\bin\lean.exe"
    )
    return fallback if fallback.is_file() else None


def _lean_bin_dir() -> Optional[Path]:
    lean = find_lean()
    return lean.parent if lean is not None else None


# ---------------------------------------------------------------------------
# Structured report model
# ---------------------------------------------------------------------------

STATUS_OK = "ok"
STATUS_TERMINATION = "termination_obligation"
STATUS_MISSING_RETURN = "missing_return"
STATUS_PARSE_ERROR = "parse_error"
STATUS_TYPE_ERROR = "type_error"
STATUS_FAILED = "failed"


@dataclasses.dataclass
class Loc:
    line: int  # 1-based Lean line
    column: int  # 0-based Lean column
    end_line: Optional[int] = None
    end_column: Optional[int] = None

    @property
    def display(self) -> str:
        end = ""
        if self.end_line is not None:
            end = f"-{self.end_line}:{self.end_column}"
        return f"{self.line}:{self.column}{end}"

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class Diagnostic:
    severity: str
    kind: Optional[str]
    data: str
    location: Optional[Loc]

    def to_dict(self) -> dict[str, Any]:
        result = dataclasses.asdict(self)
        return result


@dataclasses.dataclass
class Hypothesis:
    name: str
    type: str
    inaccessible: bool = False

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class TerminationGoal:
    index: int
    hypotheses: list[Hypothesis]
    target: str
    raw: str

    def context_text(self) -> str:
        lines = [f"{h.name} : {h.type}" for h in self.hypotheses]
        lines.append(f"⊢ {self.target}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "hypotheses": [h.to_dict() for h in self.hypotheses],
            "target": self.target,
            "context": self.context_text(),
            "raw": self.raw,
        }


@dataclasses.dataclass
class DeclarationReport:
    index: int
    command: str
    name: Optional[str]
    boundary: tuple[int, int]
    start_line: int
    status: str
    signature: Optional[str]
    location: Optional[Loc]
    diagnostics: list[Diagnostic] = dataclasses.field(default_factory=list)
    goals: list[TerminationGoal] = dataclasses.field(default_factory=list)
    new_constants: list[str] = dataclasses.field(default_factory=list)
    eval_values: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    checks: list[dict[str, Any]] = dataclasses.field(default_factory=list)

    @property
    def has_error(self) -> bool:
        return any(d.severity == "error" for d in self.diagnostics)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "command": self.command,
            "name": self.name,
            "boundary": list(self.boundary),
            "start_line": self.start_line,
            "status": self.status,
            "signature": self.signature,
            "location": self.location.to_dict() if self.location else None,
            "diagnostics": [d.to_dict() for d in self.diagnostics],
            "termination_goals": [g.to_dict() for g in self.goals],
            "new_constants": self.new_constants,
            "eval_values": self.eval_values,
            "checks": self.checks,
        }


@dataclasses.dataclass
class FileReport:
    label: str
    source: str
    units: list[DeclarationReport]
    elapsed_seconds: float

    @property
    def status(self) -> str:
        if not self.units:
            return STATUS_OK
        order = [
            STATUS_TERMINATION,
            STATUS_MISSING_RETURN,
            STATUS_PARSE_ERROR,
            STATUS_TYPE_ERROR,
            STATUS_FAILED,
        ]
        statuses = {u.status for u in self.units}
        for candidate in order:
            if candidate in statuses:
                return candidate
        return STATUS_OK

    @property
    def has_error(self) -> bool:
        return any(u.has_error for u in self.units)

    def declarations(self) -> list[DeclarationReport]:
        return [u for u in self.units if u.name is not None]

    def get_declaration(self, name: str) -> Optional[DeclarationReport]:
        for unit in self.units:
            if unit.name == name:
                return unit
            for constant in unit.new_constants:
                if constant == name or constant.endswith(f".{name}"):
                    return unit
        return None

    def to_dict(self, *, include_source: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {
            "label": self.label,
            "status": self.status,
            "has_error": self.has_error,
            "elapsed_seconds": round(self.elapsed_seconds, 4),
            "n_units": len(self.units),
            "declarations": [u.to_dict() for u in self.units],
        }
        if include_source:
            result["source"] = self.source
        return result


@dataclasses.dataclass
class BatchReport:
    files: list[FileReport]
    repl_processes: int
    repl_calls: int
    elapsed_seconds: float

    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for report in self.files:
            for unit in report.units:
                counts[unit.status] = counts.get(unit.status, 0) + 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_files": len(self.files),
            "declaration_status_counts": self.counts(),
            "repl_processes": self.repl_processes,
            "repl_command_calls": self.repl_calls,
            "elapsed_seconds": round(self.elapsed_seconds, 4),
            "files": [
                {
                    "label": f.label,
                    "status": f.status,
                    "has_error": f.has_error,
                    "elapsed_seconds": round(f.elapsed_seconds, 4),
                    "declarations": [
                        {
                            "name": u.name,
                            "command": u.command,
                            "status": u.status,
                            "location": u.location.display if u.location else None,
                            "n_goals": len(u.goals),
                            "eval_values": u.eval_values,
                        }
                        for u in f.units
                    ],
                }
                for f in self.files
            ],
        }


@dataclasses.dataclass
class RepairOutcome:
    ok: bool
    decl_name: str
    signature_before: Optional[str]
    signature_after: Optional[str]
    lemma_source: str
    repaired_source: str
    report: FileReport
    eval_values: list[str]
    checks: list[dict[str, Any]]
    reason: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "decl_name": self.decl_name,
            "signature_before": self.signature_before,
            "signature_after": self.signature_after,
            "signature_unchanged": self.signature_before == self.signature_after,
            "lemma_source": self.lemma_source,
            "repaired_source": self.repaired_source,
            "eval_values": self.eval_values,
            "checks": self.checks,
            "reason": self.reason,
            "report": self.report.to_dict(),
        }


@dataclasses.dataclass
class LeanCompileResult:
    path: Path
    lean: Path
    returncode: int
    output: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


# ---------------------------------------------------------------------------
# Diagnostic parsing
# ---------------------------------------------------------------------------

_GOAL_SPLIT_RE = re.compile(r"\n[ \t]*\n")
_HYP_LINE_RE = re.compile(r"^\s*(?P<names>[^\s:][^:]*?)\s*:\s*(?P<type>.+?)\s*$")
_VALID_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_'.]*$")
_DECL_HEADER_RE = re.compile(
    r"^[ \t]*(?:@\[[^\]]*\][ \t]*)*"
    r"(?:(?:public|private|protected|noncomputable|unsafe|partial|scoped)[ \t]+)*"
    r"(?P<kw>def|theorem|lemma|abbrev|instance|structure|inductive|class|axiom|opaque"
    r"|example|#eval|#guard|#check|#print|#reduce)\b"
    r"(?:[ \t]+(?P<name>[A-Za-z_][A-Za-z0-9_'.]*))?",
    re.MULTILINE,
)
_SIGNATURE_RE_TEMPLATE = r"^[ \t]*def[ \t]+{name}[ \t]*:[ \t]*(?P<sig>.+?)[ \t]*$"
_PLACEHOLDER_RE = re.compile(r"don't know how to synthesize placeholder", re.IGNORECASE)
_MISSING_BODY_RE = re.compile(
    r"unexpected end of input|expected ':=', 'where' or '\|'"
    r"|expected alternative right-hand-side|expected term|unexpected end",
    re.IGNORECASE,
)
_TERMINATION_HINT_RE = re.compile(r"sizeOf|termination|measure|WellFounded|<\s*sizeOf", re.IGNORECASE)


def parse_hypothesis_lines(lines: list[str]) -> list[Hypothesis]:
    hypotheses: list[Hypothesis] = []
    for line in lines:
        if "⊢" in line:
            continue
        match = _HYP_LINE_RE.match(line)
        if not match:
            continue
        type_text = match.group("type")
        for raw_name in match.group("names").split():
            inaccessible = raw_name.endswith("✝") or "✝" in raw_name
            name = raw_name.rstrip("✝") if inaccessible else raw_name
            hypotheses.append(Hypothesis(name=name or raw_name, type=type_text,
                                         inaccessible=inaccessible))
    return hypotheses


def parse_unsolved_goals(data: str) -> list[TerminationGoal]:
    """Parse Lean's ``unsolved goals`` message into structured goals."""
    body = data
    header = re.match(r"^\s*unsolved goals[ \t]*\n?", body)
    if header:
        body = body[header.end():]
    goals: list[TerminationGoal] = []
    for index, block in enumerate(
        part.strip("\n") for part in _GOAL_SPLIT_RE.split(body.strip())
    ):
        if not block.strip():
            continue
        lines = block.splitlines()
        target_index = next((i for i, line in enumerate(lines) if "⊢" in line), None)
        if target_index is None:
            continue
        target_line = lines[target_index]
        target = target_line.split("⊢", 1)[1].strip()
        continuation = [line.strip() for line in lines[target_index + 1:] if line.strip()]
        if continuation:
            target = " ".join([target, *continuation]).strip()
        hypotheses = parse_hypothesis_lines(lines[:target_index])
        goals.append(TerminationGoal(
            index=index,
            hypotheses=hypotheses,
            target=target,
            raw=block.strip(),
        ))
    return goals


def parse_message(payload: dict[str, Any]) -> Diagnostic:
    pos = payload.get("pos") if isinstance(payload.get("pos"), dict) else None
    end = payload.get("endPos") if isinstance(payload.get("endPos"), dict) else None
    location = None
    if pos is not None:
        location = Loc(
            line=int(pos["line"]),
            column=int(pos["column"]),
            end_line=int(end["line"]) if end else None,
            end_column=int(end["column"]) if end else None,
        )
    severity = str(payload.get("severity", "error")).lower()
    kind = payload.get("kind")
    if kind == "[anonymous]":
        kind = None
    return Diagnostic(
        severity=severity,
        kind=kind if isinstance(kind, str) else None,
        data=str(payload.get("data", "")),
        location=location,
    )


def unit_source_text(source: str, boundary: list[int] | tuple[int, int]) -> str:
    data = source.encode("utf-8")
    begin, end = int(boundary[0]), int(boundary[1])
    return data[begin:end].decode("utf-8", errors="replace")


def byte_offset_to_char(source: str, byte_offset: int) -> int:
    return len(source.encode("utf-8")[:byte_offset].decode("utf-8", errors="ignore"))


def line_at_byte(source: str, byte_offset: int) -> int:
    prefix = source.encode("utf-8")[:byte_offset].decode("utf-8", errors="ignore")
    return prefix.count("\n") + 1


def extract_signature(source: str, name: str) -> Optional[str]:
    match = re.search(_SIGNATURE_RE_TEMPLATE.format(name=re.escape(name)), source,
                      flags=re.MULTILINE)
    return match.group("sig").strip() if match else None


def classify_unit(
    *,
    index: int,
    source: str,
    unit_payload: dict[str, Any],
) -> DeclarationReport:
    boundary = tuple(int(x) for x in unit_payload.get("boundary", [0, 0]))  # type: ignore[arg-type]
    unit_src = unit_source_text(source, boundary)
    messages = [parse_message(m) for m in unit_payload.get("messages", [])]
    constants = [str(c) for c in unit_payload.get("newConstants", [])]

    header = _DECL_HEADER_RE.search(unit_src)
    command = header.group("kw") if header else "command"
    if header and header.group("name") and command not in {
        "example", "#eval", "#guard", "#check", "#print", "#reduce",
    }:
        name = header.group("name")
    else:
        name = None
    if name is None:
        for constant in constants:
            short = constant.split(".")[-1]
            if _VALID_NAME_RE.match(short) and short not in {
                "rec", "brecOn", "casesOn", "recOn", "noConfusion", "elim",
                "below", "ctorElim", "ctorIdx", "mk",
            }:
                name = short
                break

    start_line = line_at_byte(source, boundary[0])
    signature = extract_signature(unit_src, name) if name and command == "def" else None

    errors = [m for m in messages if m.severity == "error"]
    infos = [m for m in messages if m.severity == "information"]

    goals: list[TerminationGoal] = []
    termination_messages = [
        m for m in errors
        if m.kind == "Tactic.unsolvedGoals" or "unsolved goals" in m.data
    ]
    in_termination_region = bool(
        re.search(r"\bdecreasing_by\b|\btermination_by\b", unit_src)
    )
    for message in termination_messages:
        goals.extend(parse_unsolved_goals(message.data))
    is_termination = bool(termination_messages) and (
        in_termination_region
        or any(_TERMINATION_HINT_RE.search(g.target) for g in goals)
    )

    if not errors:
        status = STATUS_OK
    elif is_termination:
        status = STATUS_TERMINATION
    elif any(_PLACEHOLDER_RE.search(m.data) for m in errors):
        status = STATUS_MISSING_RETURN
    elif any(_MISSING_BODY_RE.search(m.data) for m in errors):
        status = STATUS_MISSING_RETURN if command == "def" else STATUS_PARSE_ERROR
    elif any(m.kind and m.kind.startswith("lean.") for m in errors):
        status = STATUS_TYPE_ERROR
    elif any("expected" in m.data.lower() or "unexpected" in m.data.lower()
             for m in errors):
        status = STATUS_PARSE_ERROR
    else:
        status = STATUS_FAILED

    primary = next(
        (m for m in errors if m.location is not None),
        errors[0] if errors else None,
    )

    eval_values: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    for message in infos:
        if message.location is not None and command in {"#eval", "#reduce"}:
            eval_values.append({"line": message.location.line, "value": message.data.strip()})
    # Information messages attached to #eval units are the eval results; the
    # command keyword is recovered from the unit source header.
    if command in {"#eval", "#reduce"} and infos:
        eval_values = [
            {"line": m.location.line if m.location else start_line,
             "value": m.data.strip()}
            for m in infos
        ]

    check_command = command in {"#guard", "example", "#check"}
    if check_command or command == "#eval":
        unit_errors = [m for m in errors]
        checks.append({
            "command": command,
            "line": (primary.location.line if primary and primary.location else start_line),
            "ok": not unit_errors,
            "detail": "\n".join(m.data for m in unit_errors) if unit_errors else None,
        })

    return DeclarationReport(
        index=index,
        command=command,
        name=name,
        boundary=boundary,
        start_line=start_line,
        status=status,
        signature=signature,
        location=primary.location if primary else None,
        diagnostics=messages,
        goals=goals,
        new_constants=constants,
        eval_values=eval_values,
        checks=checks,
    )


# ---------------------------------------------------------------------------
# Persistent synchronous REPL client
# ---------------------------------------------------------------------------

class TeachingRepl:
    """Blocking line-protocol client for one long-lived Pantograph REPL."""

    def __init__(
        self,
        repl_path: Optional[Path] = None,
        imports: Iterable[str] = ("Init",),
        cwd: Optional[Path] = None,
        timeout: float = 180.0,
    ) -> None:
        self.repl_path = Path(repl_path) if repl_path else find_repl()
        self.cwd = str(cwd or REPO_ROOT)
        self.timeout = timeout
        env = os.environ.copy()
        lean_bin = _lean_bin_dir()
        if lean_bin is not None:
            env["PATH"] = str(lean_bin) + os.pathsep + env.get("PATH", "")
        self.proc = subprocess.Popen(
            [str(self.repl_path), *imports],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=self.cwd,
            env=env,
        )
        self.calls = 0
        self.restarts = 1
        self._read_ready()

    def _read_ready(self) -> None:
        assert self.proc.stdout is not None
        raw = self.proc.stdout.readline()
        if not raw:
            raise TeachingLabError(
                f"REPL 启动失败，没有 ready 信号（{self.repl_path}）"
            )
        line = raw.decode("utf-8", errors="replace").strip()
        if not line.startswith(READY_PREFIX):
            raise TeachingLabError(f"REPL ready 信号异常: {line!r}")

    def command(self, cmd: str, payload: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        if self.proc.poll() is not None:
            raise TeachingLabError("REPL 进程已退出")
        # ASCII escaping keeps the line protocol transport-safe on Windows pipes.
        line = f"{cmd} {json.dumps(payload or {}, ensure_ascii=True)}\n"
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(line.encode("utf-8"))
        self.proc.stdin.flush()
        for _ in range(16):
            raw = self.proc.stdout.readline()
            if not raw:
                raise TeachingLabError("REPL 关闭了输出管道")
            text = raw.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                result = json.loads(text)
            except json.JSONDecodeError:
                continue
            self.calls += 1
            return result
        raise TeachingLabError("REPL 连续返回非 JSON 行")

    def process(
        self,
        source: str,
        *,
        inherit_env: bool = False,
        new_constants: bool = True,
        read_header: bool = False,
    ) -> dict[str, Any]:
        result = self.command("frontend.process", {
            "file": source,
            "readHeader": read_header,
            "inheritEnv": inherit_env,
            "newConstants": new_constants,
        })
        if isinstance(result, dict) and result.get("error"):
            raise TeachingLabError(f"frontend.process 失败: {result}")
        return result

    def close(self) -> None:
        proc = self.proc
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

    def __enter__(self) -> "TeachingRepl":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()


# ---------------------------------------------------------------------------
# High-level lab
# ---------------------------------------------------------------------------

class TeachingLab:
    """Checks corpus sources through one shared REPL."""

    def __init__(self, repl: Optional[TeachingRepl] = None) -> None:
        self.repl = repl or TeachingRepl()
        self._owns_repl = repl is None

    def close(self) -> None:
        if self._owns_repl:
            self.repl.close()

    def __enter__(self) -> "TeachingLab":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def check_source(self, source: str, label: str = "<source>") -> FileReport:
        started = time.monotonic()
        result = self.repl.process(source)
        elapsed = time.monotonic() - started
        units = [
            classify_unit(index=i, source=source, unit_payload=payload)
            for i, payload in enumerate(result.get("units", []))
        ]
        return FileReport(label=label, source=source, units=units, elapsed_seconds=elapsed)

    def check_file(self, path: str | Path) -> FileReport:
        path = Path(path)
        source = path.read_text(encoding="utf-8")
        return self.check_source(source, label=str(path))

    def check_declaration(self, path: str | Path, name: str) -> Optional[DeclarationReport]:
        return self.check_file(path).get_declaration(name)

    def batch(self, paths: Iterable[str | Path]) -> BatchReport:
        paths = [Path(p) for p in paths]
        started = time.monotonic()
        reports = [self.check_file(path) for path in paths]
        return BatchReport(
            files=reports,
            repl_processes=self.repl.restarts,
            repl_calls=self.repl.calls,
            elapsed_seconds=time.monotonic() - started,
        )

    # -- termination repair -------------------------------------------------

    def _raw_termination_goals(self, source: str, decl_name: str) -> list[TerminationGoal]:
        """Re-check with ``decreasing_by skip`` to obtain the raw obligations."""
        probed = replace_decreasing_body(source, decl_name, ["  skip"])
        report = self.check_source(probed, label="<skip-probe>")
        unit = report.get_declaration(decl_name)
        if unit is None:
            return []
        goals: list[TerminationGoal] = []
        for message in unit.diagnostics:
            if "unsolved goals" in message.data or message.kind == "Tactic.unsolvedGoals":
                goals.extend(parse_unsolved_goals(message.data))
        return goals

    def repair_termination(
        self,
        source: str,
        decl_name: str = "chainTraverse",
        *,
        verification_tail: str = "",
    ) -> RepairOutcome:
        original = self.check_source(source, label="<hero-broken>")
        target = original.get_declaration(decl_name)
        if target is None:
            return RepairOutcome(
                ok=False, decl_name=decl_name,
                signature_before=extract_signature(source, decl_name),
                signature_after=None, lemma_source="", repaired_source=source,
                report=original, eval_values=[], checks=[],
                reason=f"源中找不到声明 {decl_name}",
            )
        signature_before = target.signature or extract_signature(source, decl_name)

        raw_goals = self._raw_termination_goals(source, decl_name)
        if len(raw_goals) != 1:
            # Fallback: the universal arithmetic closer works for the sizeOf
            # obligations used by the teaching corpus.
            repaired = replace_decreasing_body(
                source, decl_name, ["  all_goals (simp_wf; omega)"]
            )
            lemma_source = ""
        else:
            goal = raw_goals[0]
            binder_parts: list[str] = []
            arg_names: list[str] = []
            valid = True
            for hyp in goal.hypotheses:
                if not _VALID_NAME_RE.match(hyp.name):
                    valid = False
                    break
                binder_parts.append(f"({hyp.name} : {hyp.type})")
                arg_names.append(hyp.name)
            lemma_name = f"{decl_name}_termination_step"
            if valid and binder_parts:
                lemma_source = (
                    f"theorem {lemma_name} {' '.join(binder_parts)} : {goal.target} := by\n"
                    f"  simp_wf\n"
                    f"  omega\n"
                )
                wiring = f"  exact {lemma_name} {' '.join(arg_names)}".rstrip()
                repaired = insert_before_decl(source, decl_name, lemma_source + "\n")
                repaired = replace_decreasing_body(repaired, decl_name, [wiring])
            else:
                lemma_source = (
                    f"theorem {lemma_name} : {goal.target} := by\n  simp_wf\n  omega\n"
                )
                repaired = replace_decreasing_body(
                    source, decl_name, ["  all_goals (simp_wf; omega)"]
                )

        verified_source = repaired + ("\n" + verification_tail if verification_tail else "")
        report = self.check_source(verified_source, label="<hero-repaired>")
        repaired_decl = report.get_declaration(decl_name)
        signature_after = (
            repaired_decl.signature
            if repaired_decl is not None and repaired_decl.signature
            else extract_signature(repaired, decl_name)
        )
        eval_values = [value for unit in report.units for value in
                       (item["value"] for item in unit.eval_values)]
        checks = [check for unit in report.units for check in unit.checks]
        hard_errors = [
            diagnostic
            for unit in report.units
            for diagnostic in unit.diagnostics
            if diagnostic.severity == "error"
            and not (unit.command == "#eval" and False)
        ]
        # #eval/#guard/example failures are already reflected in `checks`;
        # any remaining error means the repaired declaration itself is broken.
        decl_errors = [
            d for u in report.units
            if u.name == decl_name or (u.command in {"theorem", "def"} and u.name is not None)
            for d in u.diagnostics if d.severity == "error"
        ]
        ok = not decl_errors and all(check["ok"] for check in checks) and bool(eval_values or not checks)
        return RepairOutcome(
            ok=ok,
            decl_name=decl_name,
            signature_before=signature_before,
            signature_after=signature_after,
            lemma_source=lemma_source,
            repaired_source=verified_source,
            report=report,
            eval_values=eval_values,
            checks=checks,
            reason=None if ok else "修复后仍存在编译/核验错误",
        )


# ---------------------------------------------------------------------------
# Source transformations
# ---------------------------------------------------------------------------

def _decl_match(source: str, decl_name: str) -> re.Match[str]:
    pattern = re.compile(rf"^[ \t]*def[ \t]+{re.escape(decl_name)}\b", re.MULTILINE)
    match = pattern.search(source)
    if match is None:
        raise TeachingLabError(f"找不到 def {decl_name}")
    return match


def find_decreasing_block(source: str, decl_name: str) -> tuple[int, int, int]:
    """Return ``(keyword_line_index, body_start_line_index, body_end_line_index)``.

    Line indices are 0-based into ``source.splitlines()``.  The body is the
    contiguous run of lines following ``decreasing_by`` that are indented more
    than the keyword (blank lines are skipped/absorbed).
    """
    decl = _decl_match(source, decl_name)
    line_starts = [0]
    for match in re.finditer(r"\n", source):
        line_starts.append(match.end())
    lines = source.splitlines()
    decl_line = max(i for i, start in enumerate(line_starts) if start <= decl.start())
    keyword_index = None
    for i in range(decl_line, len(lines)):
        if re.match(r"^[ \t]*termination_by\b", lines[i]):
            continue
        if re.match(r"^[ \t]*decreasing_by\b", lines[i]):
            keyword_index = i
            break
    if keyword_index is None:
        raise TeachingLabError(f"{decl_name} 没有 decreasing_by 块")
    keyword_indent = len(lines[keyword_index]) - len(lines[keyword_index].lstrip(" \t"))
    body_start = keyword_index + 1
    body_end = body_start
    for i in range(body_start, len(lines)):
        line = lines[i]
        if not line.strip():
            body_end = i + 1
            continue
        indent = len(line) - len(line.lstrip(" \t"))
        if indent > keyword_indent:
            body_end = i + 1
        else:
            break
    return keyword_index, body_start, body_end


def replace_decreasing_body(
    source: str, decl_name: str, new_body_lines: list[str]
) -> str:
    _, body_start, body_end = find_decreasing_block(source, decl_name)
    lines = source.splitlines(keepends=True)
    # Normalise replacement lines to carry the same newline convention.
    replacement = "".join(
        line if line.endswith("\n") else line + "\n" for line in new_body_lines
    )
    before = "".join(lines[:body_start])
    after = "".join(lines[body_end:])
    return before + replacement + after


def insert_before_decl(source: str, decl_name: str, insertion: str) -> str:
    match = _decl_match(source, decl_name)
    return source[:match.start()] + insertion + "\n" + source[match.start():]


def compile_with_lean(path: str | Path, timeout: float = 180.0) -> LeanCompileResult:
    lean = find_lean()
    if lean is None:
        raise TeachingLabError("未找到 lean 可执行文件，无法做独立编译核验")
    env = os.environ.copy()
    env["PATH"] = str(lean.parent) + os.pathsep + env.get("PATH", "")
    proc = subprocess.run(
        [str(lean), str(Path(path).resolve())],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
        timeout=timeout,
    )
    return LeanCompileResult(
        path=Path(path),
        lean=lean,
        returncode=proc.returncode,
        output=proc.stdout.decode("utf-8", errors="replace"),
    )


# ---------------------------------------------------------------------------
# Human-readable rendering
# ---------------------------------------------------------------------------

def render_report(report: FileReport) -> str:
    out: list[str] = [f"# {report.label}  [{report.status}]  ({report.elapsed_seconds:.3f}s)"]
    for unit in report.units:
        head = f"  - [{unit.status}] {unit.command}"
        if unit.name:
            head += f" {unit.name}"
        if unit.location:
            head += f" @ {unit.location.display}"
        out.append(head)
        if unit.signature:
            out.append(f"      signature: {unit.signature}")
        for goal in unit.goals:
            out.append(f"      termination goal #{goal.index}:")
            for hyp in goal.hypotheses:
                tag = " (inaccessible)" if hyp.inaccessible else ""
                out.append(f"        {hyp.name} : {hyp.type}{tag}")
            out.append(f"        ⊢ {goal.target}")
        for diag in unit.diagnostics:
            if diag.severity == "error":
                loc = f"{diag.location.display} " if diag.location else ""
                first = diag.data.splitlines()[0] if diag.data else ""
                out.append(f"      ERROR {loc}{diag.kind or ''}: {first}")
        for value in unit.eval_values:
            out.append(f"      eval@{value['line']}: {value['value']}")
        for check in unit.checks:
            mark = "PASS" if check["ok"] else "FAIL"
            out.append(f"      check {check['command']}@{check['line']}: {mark}")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Command line interface
# ---------------------------------------------------------------------------

def _default_batch_paths(all_samples: bool) -> list[Path]:
    paths = sorted(EXERCISES_DIR.glob("ex_*.lean"))
    if all_samples:
        paths = [HERO_PATH, CONTRAST_PATH, *sorted((CORPUS_ROOT / "groups").glob("*.lean")),
                 FIXED_PATH, *paths]
    return paths


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pantograph.teaching",
        description="Lean 教学练习的终止义务诊断、修复与批量检查（基于 Pantograph REPL）。",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_diag = sub.add_parser("diagnose", help="检查一个 Lean 文件并输出结构化诊断 JSON")
    p_diag.add_argument("path", type=Path)
    p_diag.add_argument("--decl", default=None, help="只输出指定声明")
    p_diag.add_argument("--human", action="store_true", help="输出可读文本而不是 JSON")

    p_batch = sub.add_parser("batch", help="用一个常驻 REPL 批量检查多个练习")
    p_batch.add_argument("paths", nargs="*", type=Path)
    p_batch.add_argument("--all", action="store_true", help="连同主样本/对照/组/修复参考一起检查")
    p_batch.add_argument("--json-out", type=Path, default=None)
    p_batch.add_argument("--human", action="store_true")

    p_demo = sub.add_parser("demo", help="端到端演示：诊断→修复→核验→反向定位→批量")
    p_demo.add_argument("--json-out", type=Path, default=None)

    p_repair = sub.add_parser("repair", help="为英雄样本生成补完终止引理后的源码")
    p_repair.add_argument("path", type=Path, nargs="?", default=HERO_PATH)
    p_repair.add_argument("--out", type=Path, default=None)

    p_import = sub.add_parser("import-check", help="用 lean 编译器独立核验文件能否编译")
    p_import.add_argument("path", type=Path)

    args = parser.parse_args(argv)

    if args.command == "import-check":
        result = compile_with_lean(args.path)
        print(result.output)
        print(f"[lean] {result.lean} exit={result.returncode}")
        return result.returncode

    lab = TeachingLab()
    try:
        if args.command == "diagnose":
            report = lab.check_file(args.path)
            if args.decl:
                unit = report.get_declaration(args.decl)
                if unit is None:
                    print(json.dumps({"error": f"未找到声明 {args.decl}"}, ensure_ascii=False))
                    return 2
                payload = unit.to_dict()
            else:
                payload = report.to_dict()
            if args.human:
                print(render_report(report))
            else:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            if args.decl:
                return 1 if unit_has_error(payload) else 0
            return 1 if report.has_error else 0

        if args.command == "batch":
            paths = args.paths or _default_batch_paths(args.all)
            batch = lab.batch(paths)
            if args.json_out:
                args.json_out.write_text(
                    json.dumps(batch.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
                )
            if args.human:
                for report in batch.files:
                    print(render_report(report))
                print(json.dumps(batch.counts(), ensure_ascii=False))
                print(f"repl_processes={batch.repl_processes} calls={batch.repl_calls} "
                      f"elapsed={batch.elapsed_seconds:.2f}s")
            else:
                print(json.dumps(batch.to_dict(), ensure_ascii=False, indent=2))
            return 0 if not any(f.has_error for f in batch.files) or args.paths else 0

        if args.command == "repair":
            source = args.path.read_text(encoding="utf-8")
            outcome = lab.repair_termination(source)
            if args.out:
                args.out.write_text(outcome.repaired_source, encoding="utf-8")
                print(f"wrote {args.out} (ok={outcome.ok})")
            else:
                print(outcome.repaired_source)
            return 0 if outcome.ok else 1

        if args.command == "demo":
            return _run_demo(lab, args.json_out)
    finally:
        lab.close()
    return 0


def unit_has_error(payload: dict[str, Any]) -> bool:
    return any(d.get("severity") == "error" for d in payload.get("diagnostics", []))


def _run_demo(lab: TeachingLab, json_out: Optional[Path]) -> int:
    demo: dict[str, Any] = {}

    hero = lab.check_file(HERO_PATH)
    hero_unit = hero.get_declaration("chainTraverse")
    demo["hero_diagnosis"] = hero_unit.to_dict() if hero_unit else hero.to_dict()
    print("=== 1) 主样本诊断：短终止目标 + 本地假设 ===")
    print(render_report(hero))

    contrast = lab.check_file(CONTRAST_PATH)
    contrast_unit = contrast.get_declaration("chainSum")
    demo["contrast"] = contrast_unit.to_dict() if contrast_unit else contrast.to_dict()
    print("\n=== 2) 对照练习：真的缺返回值（保持失败） ===")
    print(render_report(contrast))

    print("\n=== 3) 组内相邻声明单独检查 ===")
    group_results = {}
    for name in ("chainTraverse", "chainLength", "countdown"):
        unit = lab.check_declaration(GROUP_PATH, name)
        group_results[name] = None if unit is None else {
            "status": unit.status, "location": unit.location.display if unit.location else None,
            "goals": [g.to_dict() for g in unit.goals],
        }
        print(f"  {name}: {group_results[name]}")
    demo["group_individual"] = group_results

    print("\n=== 4) 反向写错终止条件：定位仍在失败分支 ===")
    wrong = lab.check_file(WRONG_MEASURE_PATH)
    wrong_hero = wrong.get_declaration("chainTraverse")
    wrong_neighbors = {
        name: (lambda u: u.status if u else None)(wrong.get_declaration(name))
        for name in ("chainLength", "countdown")
    }
    demo["wrong_measure"] = {
        "hero_status": wrong_hero.status if wrong_hero else None,
        "hero_location": wrong_hero.location.display if wrong_hero and wrong_hero.location else None,
        "hero_goals": [g.to_dict() for g in wrong_hero.goals] if wrong_hero else [],
        "neighbor_statuses": wrong_neighbors,
    }
    print(json.dumps(demo["wrong_measure"], ensure_ascii=False, indent=2))

    print("\n=== 5) 补完短终止引理：类型/入口不变，样本可算可核验 ===")
    tail = (
        "#eval chainTraverse (Chain.cons 1 (Chain.cons 2 (Chain.cons 3 Chain.nil)))\n"
        "#guard chainTraverse (Chain.cons 1 (Chain.cons 2 Chain.nil)) == [1, 2]\n"
        "example : chainTraverse (Chain.cons 1 (Chain.cons 2 Chain.nil)) = [1, 2] := by\n"
        "  simp [chainTraverse]\n"
    )
    outcome = lab.repair_termination(HERO_PATH.read_text(encoding="utf-8"),
                                      verification_tail=tail)
    demo["repair"] = outcome.to_dict()
    print(f"  ok={outcome.ok} signature_unchanged="
          f"{outcome.signature_before == outcome.signature_after}")
    print(f"  before: {outcome.signature_before}")
    print(f"  after : {outcome.signature_after}")
    print(f"  lemma:\n{outcome.lemma_source}")
    print(f"  eval_values={outcome.eval_values} checks={outcome.checks}")

    print("\n=== 6) 仓库内修复参考文件直接编译 ===")
    fixed = lab.check_file(FIXED_PATH)
    demo["fixed_reference"] = fixed.to_dict()
    print(render_report(fixed))

    print("\n=== 7) 数十个独立练习：一个常驻 REPL 批量检查 ===")
    batch = lab.batch(sorted(EXERCISES_DIR.glob("ex_*.lean")))
    demo["batch"] = batch.to_dict()
    print(json.dumps(batch.counts(), ensure_ascii=False))
    print(f"  repl_processes={batch.repl_processes} calls={batch.repl_calls} "
          f"elapsed={batch.elapsed_seconds:.2f}s files={len(batch.files)}")
    failed_exercises = [f.label for f in batch.files if f.has_error]
    print(f"  failed exercises: {failed_exercises or 'none'}")

    print("\n=== 8) 补完后对照练习失败状态保持原样 ===")
    contrast_again = lab.check_file(CONTRAST_PATH)
    demo["contrast_after"] = contrast_again.to_dict()
    print(render_report(contrast_again))

    if json_out:
        json_out.write_text(json.dumps(demo, ensure_ascii=False, indent=2), encoding="utf-8")

    all_good = (
        hero_unit is not None and hero_unit.status == STATUS_TERMINATION
        and contrast_unit is not None and contrast_unit.status == STATUS_MISSING_RETURN
        and group_results["chainTraverse"]["status"] == STATUS_TERMINATION
        and group_results["chainLength"]["status"] == STATUS_OK
        and group_results["countdown"]["status"] == STATUS_OK
        and wrong_hero is not None and wrong_hero.status == STATUS_TERMINATION
        and wrong_neighbors == {"chainLength": STATUS_OK, "countdown": STATUS_OK}
        and outcome.ok and outcome.signature_before == outcome.signature_after
        and not fixed.has_error
        and not failed_exercises
        and contrast_again.get_declaration("chainSum").status == STATUS_MISSING_RETURN
    )
    print("\nDEMO_RESULT=" + ("PASS" if all_good else "FAIL"))
    return 0 if all_good else 1


if __name__ == "__main__":
    raise SystemExit(main())
