"""
Verified archiving and resumption of Pantograph proof obligations.

A native Pantograph goal pickle can be opened in another Lean process, but that
does not prove that the current work tree contains the same proof obligation.
This module adds an immutable sidecar record, declaration-level dependency
fingerprints, explicit verification states, and process-local state handling.
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import functools
import hashlib
import json
import os
import queue
import shutil
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Protocol

from .expr import GoalState


SCHEMA_VERSION = 2
RECORD_INDEX_SCHEMA = "gsb-pantograph-goal-archive-index/1"
MANIFEST_SCHEMA = "gsb-pantograph-dependency-manifest/1"


class RecoveryStatus(str, Enum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    MISMATCH = "mismatch"
    NOT_FOUND = "not_found"
    ERROR = "error"


class RecoveryError(Exception):
    """Base class for recovery failures."""


class ArchiveNotFoundError(RecoveryError):
    """The requested archive record does not exist."""


class AmbiguousArchiveError(RecoveryError):
    """A name has multiple records and no record id was supplied."""

    def __init__(self, name: str, candidates: list[dict[str, Any]]):
        super().__init__(f"Archive name {name!r} has {len(candidates)} records")
        self.name = name
        self.candidates = candidates


class LeanProcessError(RecoveryError):
    """The Lean REPL process or protocol failed."""


class LeanSourceError(RecoveryError):
    """A Lean source file produced an error during loading."""


class DependencyAnalysisError(RecoveryError):
    """Dependency fingerprint analysis could not be completed."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_record_id() -> str:
    return "rec_" + uuid.uuid4().hex[:16]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str, encoding: str = "utf-8") -> str:
    return sha256_bytes(text.encode(encoding))


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_json(value: Any) -> str:
    return sha256_text(canonical_json(value))


def slugify_name(name: str) -> str:
    chars = []
    for char in name:
        if char.isalnum() or char in ".-_":
            chars.append(char)
        else:
            chars.append("_")
    slug = "".join(chars).strip("._") or "goal"
    return slug[:120]


def jsonable(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if dataclasses.is_dataclass(value):
        return {key: jsonable(item) for key, item in dataclasses.asdict(value).items()}
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(item) for item in value]
    return value


@dataclasses.dataclass
class CachedFile:
    path: Path
    data: bytes
    mtime_ns: int
    size: int


class SharedFileCache:
    """One in-memory copy of each resolved file for a recovery store."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._files: dict[Path, CachedFile] = {}
        self.cache_hits = 0
        self.cache_misses = 0
        self.bytes_read = 0

    def read_bytes(self, path: str | Path) -> bytes:
        resolved = Path(path).resolve()
        with self._lock:
            stat_result = resolved.stat()
            cached = self._files.get(resolved)
            if (
                cached is not None
                and cached.mtime_ns == stat_result.st_mtime_ns
                and cached.size == stat_result.st_size
            ):
                self.cache_hits += 1
                return cached.data
            data = resolved.read_bytes()
            self._files[resolved] = CachedFile(
                resolved,
                data,
                stat_result.st_mtime_ns,
                stat_result.st_size,
            )
            self.cache_misses += 1
            self.bytes_read += len(data)
            return data

    def read_text(self, path: str | Path, encoding: str = "utf-8") -> str:
        return self.read_bytes(path).decode(encoding)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "unique_files": len(self._files),
                "cache_hits": self.cache_hits,
                "cache_misses": self.cache_misses,
                "bytes_read_from_disk": self.bytes_read,
                "bytes_resident": sum(len(item.data) for item in self._files.values()),
            }


def extract_position_slice(text: str, start: dict[str, Any] | None, end: dict[str, Any] | None) -> str | None:
    if not start or not end:
        return None
    lines = text.splitlines(keepends=True)
    if not lines:
        return None

    def offset(position: dict[str, Any]) -> int:
        line_number = int(position.get("line", 1))
        line_index = max(0, min(line_number - 1, len(lines) - 1))
        line_start = sum(len(lines[index]) for index in range(line_index))
        column = int(position.get("column", 0))
        return line_start + max(0, min(column, len(lines[line_index])))

    begin = offset(start)
    finish = offset(end)
    if finish < begin:
        finish = begin
    return text[begin:finish].replace("\r\n", "\n").replace("\r", "\n")


def default_repl_path() -> Path:
    package_dir = Path(__file__).resolve().parent
    for candidate in (
        package_dir / "pantograph-repl.exe",
        package_dir / "pantograph-repl",
    ):
        if candidate.exists():
            return candidate
    found = shutil.which("pantograph-repl")
    if found:
        return Path(found)
    return package_dir / "pantograph-repl"

def _toolchain_info_uncached() -> dict[str, Any]:
    info: dict[str, Any] = {
        "lean_version": None,
        "lean_path": None,
        "repl_version": None,
        "repl_sha256": None,
        "toolchain_file": None,
    }
    lean = shutil.which("lean")
    if lean:
        info["lean_path"] = lean
        try:
            info["lean_version"] = subprocess.check_output(
                [lean, "--version"], text=True, timeout=20
            ).strip()
        except (OSError, subprocess.SubprocessError):
            info["lean_version"] = None

    repl = default_repl_path()
    if repl.exists():
        info["repl_sha256"] = sha256_bytes(repl.read_bytes())
        try:
            info["repl_version"] = subprocess.check_output(
                [str(repl), "--version"], text=True, timeout=20
            ).strip()
        except (OSError, subprocess.SubprocessError):
            info["repl_version"] = None

    toolchain_file = Path(__file__).resolve().parent / "lean-toolchain"
    if toolchain_file.exists():
        info["toolchain_file"] = toolchain_file.read_text(encoding="utf-8").strip()
    return info

@functools.lru_cache(maxsize=1)
def toolchain_info() -> dict[str, Any]:
    return _toolchain_info_uncached()


class LeanBackend(Protocol):
    def call(self, command: str, payload: dict[str, Any]) -> dict[str, Any]: ...

    def close(self) -> None: ...


class ReplClient:
    """Synchronous line-JSON client for the bundled Pantograph REPL."""

    def __init__(
        self,
        project_path: str | Path,
        repl_path: str | Path | None = None,
        imports: Sequence[str] = ("Init",),
        timeout: float = 120.0,
    ) -> None:
        self.project_path = Path(project_path).resolve()
        self.project_path.mkdir(parents=True, exist_ok=True)
        self.repl_path = Path(repl_path).resolve() if repl_path else default_repl_path()
        self.timeout = timeout
        self._lock = threading.Lock()
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._stderr_tail: collections.deque[str] = collections.deque(maxlen=80)
        self.closed = False

        environment = os.environ.copy()
        lean_executable = shutil.which("lean")
        if lean_executable:
            environment["PATH"] = str(Path(lean_executable).parent) + os.pathsep + environment.get("PATH", "")
        environment.setdefault("PYTHONUTF8", "1")
        environment.setdefault("PYTHONIOENCODING", "utf-8")

        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        self.proc = subprocess.Popen(
            [str(self.repl_path), *imports],
            cwd=str(self.project_path),
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            creationflags=creationflags,
        )
        self._stdout_thread = threading.Thread(target=self._read_stdout, daemon=True)
        self._stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()
        ready = self._read_line()
        if ready != "ready.":
            self.close()
            raise LeanProcessError(f"REPL did not become ready: {ready!r}; stderr={''.join(self._stderr_tail)}")
        self.call("options.set", {"printExprAST": False})

    def set_expression_ast(self, enabled: bool) -> dict[str, Any]:
        return self.call("options.set", {"printExprAST": enabled})

    def _read_stdout(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self._queue.put(line.rstrip("\r\n"))
        self._queue.put(None)

    def _read_stderr(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self._stderr_tail.append(line)

    def _read_line(self) -> str:
        try:
            line = self._queue.get(timeout=self.timeout)
        except queue.Empty as exc:
            raise LeanProcessError("Timed out waiting for Pantograph REPL response") from exc
        if line is None:
            raise LeanProcessError(f"Pantograph REPL closed; stderr={''.join(self._stderr_tail)}")
        return line

    def call(self, command: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self.closed or self.proc.poll() is not None:
                raise LeanProcessError("Pantograph REPL is not running")
            assert self.proc.stdin is not None
            serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            self.proc.stdin.write(f"{command} {serialized}\n")
            self.proc.stdin.flush()
            line = self._read_line()
        try:
            result = json.loads(line)
        except json.JSONDecodeError as exc:
            raise LeanProcessError(f"Invalid JSON from REPL: {line[:1000]}") from exc
        if not isinstance(result, dict):
            raise LeanProcessError(f"Unexpected REPL response type: {type(result).__name__}")
        return result

    def process_source(self, path: str | Path, inherit_env: bool = True) -> dict[str, Any]:
        result = self.call(
            "frontend.process",
            {
                "fileName": str(Path(path).resolve()),
                "inheritEnv": inherit_env,
                "newConstants": True,
                "readHeader": False,
            },
        )
        if result.get("error"):
            raise LeanSourceError(f"{result.get('error')}: {result.get('desc')}")
        errors = []
        for unit in result.get("units", []):
            for message in unit.get("messages", []):
                if message.get("severity") == "error":
                    errors.append(message)
        if errors:
            raise LeanSourceError(json.dumps(errors, ensure_ascii=False))
        return result

    def inspect(self, name: str) -> dict[str, Any]:
        return self.call(
            "env.inspect",
            {
                "name": name,
                "value": True,
                "dependency": True,
                "source": True,
            },
        )

    def start_goal(self, expression: str) -> dict[str, Any]:
        return self.call("goal.start", {"expr": expression})

    def print_goals(self, state_id: int) -> dict[str, Any]:
        return self.call("goal.print", {"stateId": state_id, "goals": True})

    def print_root(self, state_id: int) -> dict[str, Any]:
        return self.call("goal.print", {"stateId": state_id, "rootExpr": True})

    def save_goal(self, state_id: int, path: str | Path) -> dict[str, Any]:
        return self.call("goal.save", {"id": state_id, "path": str(Path(path).resolve())})

    def load_goal(self, path: str | Path) -> dict[str, Any]:
        return self.call("goal.load", {"path": str(Path(path).resolve())})

    def tactic(
        self,
        state_id: int,
        tactic: str,
        goal_id: int | None = None,
        auto_resume: bool | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"stateId": state_id, "tactic": tactic}
        if goal_id is not None:
            payload["goalId"] = goal_id
        if auto_resume is not None:
            payload["autoResume"] = auto_resume
        return self.call("goal.tactic", payload)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        finally:
            for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass

    def __enter__(self) -> "ReplClient":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()


class ServerBackend:
    """Adapter for an existing synchronous :class:`pantograph.Server`."""

    def __init__(self, server: Any) -> None:
        self.server = server

    def call(self, command: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.server.run(command, payload)

    def close(self) -> None:
        self.server._close()


@dataclasses.dataclass(frozen=True)
class LegacyRecord:
    path: Path
    sha256: str
    size: int


def read_legacy_record(path: str | Path) -> LegacyRecord:
    candidate = Path(path).resolve()
    if candidate.is_dir():
        pickles = sorted(p for p in candidate.iterdir() if p.is_file() and p.suffix in {".pickle", ".pkl", ".olean"})
        if len(pickles) != 1:
            raise RecoveryError(f"Legacy record directory must contain one goal pickle: {candidate}")
        candidate = pickles[0]
    if not candidate.is_file():
        raise ArchiveNotFoundError(f"Legacy record not found: {candidate}")
    data = candidate.read_bytes()
    return LegacyRecord(candidate, sha256_bytes(data), len(data))


@dataclasses.dataclass
class ArchiveRecord:
    record_id: str
    name: str
    created_at: str
    project_root: str
    manifest: dict[str, Any]
    schema_version: int = SCHEMA_VERSION
    state_snapshot: dict[str, Any] = dataclasses.field(default_factory=dict)
    metadata: dict[str, Any] = dataclasses.field(default_factory=dict)
    record_dir: Path | None = dataclasses.field(default=None, compare=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "record_id": self.record_id,
            "name": self.name,
            "created_at": self.created_at,
            "project_root": self.project_root,
            "manifest": self.manifest,
            "state_snapshot": self.state_snapshot,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], record_dir: Path) -> "ArchiveRecord":
        return cls(
            record_id=data["record_id"],
            name=data["name"],
            created_at=data["created_at"],
            project_root=data["project_root"],
            manifest=data.get("manifest", {}),
            schema_version=data.get("schema_version", 1),
            state_snapshot=data.get("state_snapshot", {}),
            metadata=data.get("metadata", {}),
            record_dir=record_dir,
        )

    @property
    def native_path(self) -> Path:
        if self.record_dir is None:
            raise RecoveryError("Record was not loaded from an archive directory")
        return self.record_dir / "goal.pickle"

    @property
    def record_path(self) -> Path:
        if self.record_dir is None:
            raise RecoveryError("Record was not loaded from an archive directory")
        return self.record_dir / "record.json"


class ArchiveStore:
    """Immutable named records with unique record identities."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.records_root = self.root / "records"
        self.index_path = self.root / "index.json"
        self.cache = SharedFileCache()
        self._lock = threading.RLock()
        self._index = self._load_index()

    def _load_index(self) -> dict[str, Any]:
        if self.index_path.exists():
            try:
                data = json.loads(self.index_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                data = {}
        else:
            data = {}
        data.setdefault("schema", RECORD_INDEX_SCHEMA)
        data.setdefault("names", {})
        data.setdefault("records", {})
        return data

    def _save_index_locked(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = self.index_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(self._index, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        temporary.replace(self.index_path)

    def record_directory(self, name: str, record_id: str) -> Path:
        return self.records_root / slugify_name(name) / record_id

    def write_record(self, record: ArchiveRecord, state_summary: dict[str, Any]) -> Path:
        if not record.record_id.startswith("rec_"):
            record.record_id = new_record_id()
        record_dir = self.record_directory(record.name, record.record_id)
        record_dir.mkdir(parents=True, exist_ok=True)
        record.record_dir = record_dir
        (record_dir / "record.json").write_text(
            json.dumps(record.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        summary = {
            "record_id": record.record_id,
            "name": record.name,
            "created_at": record.created_at,
            "record_path": str(record.record_path),
            "native_path": str(record.native_path),
            "state_summary": state_summary,
        }
        with self._lock:
            self._index["names"].setdefault(record.name, []).append(summary)
            self._index["records"][record.record_id] = {
                "name": record.name,
                "record_path": str(record.record_path),
                "created_at": record.created_at,
            }
            self._save_index_locked()
        return record_dir

    def list_records(self, name: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if name is not None:
                return list(self._index["names"].get(name, []))
            return [summary for summaries in self._index["names"].values() for summary in summaries]

    def resolve(
        self,
        record_id: str | None = None,
        name: str | None = None,
        record_path: str | Path | None = None,
    ) -> ArchiveRecord:
        if record_path is not None:
            path = Path(record_path).resolve()
            if path.is_dir():
                path = path / "record.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            return ArchiveRecord.from_dict(data, path.parent)

        with self._lock:
            if record_id is not None:
                entry = self._index["records"].get(record_id)
                if entry is None:
                    raise ArchiveNotFoundError(f"No archive record with id {record_id}")
                path = Path(entry["record_path"])
            elif name is not None:
                candidates = list(self._index["names"].get(name, []))
                if not candidates:
                    raise ArchiveNotFoundError(f"No archive record named {name!r}")
                if len(candidates) > 1:
                    raise AmbiguousArchiveError(name, candidates)
                path = Path(candidates[-1]["record_path"])
            else:
                raise RecoveryError("Either record_id, name, or record_path is required")
        data = json.loads(path.read_text(encoding="utf-8"))
        return ArchiveRecord.from_dict(data, path.parent)


def goal_summary(goal: dict[str, Any]) -> dict[str, Any]:
    target = goal.get("target") or {}
    return {
        "local_name": goal.get("name"),
        "user_name": goal.get("userName"),
        "fragment": goal.get("fragment"),
        "target_pp": target.get("pp") if isinstance(target, dict) else str(target),
        "variables": [
            {
                "name": variable.get("userName"),
                "type": (variable.get("type") or {}).get("pp") if isinstance(variable.get("type"), dict) else variable.get("type"),
                "value": (variable.get("value") or {}).get("pp") if isinstance(variable.get("value"), dict) else variable.get("value"),
            }
            for variable in goal.get("vars", [])
        ],
    }


class DependencyAnalyzer:
    def __init__(self, backend: LeanBackend, cache: SharedFileCache | None = None):
        self.backend = backend
        self.cache = cache or SharedFileCache()

    def _is_project_constant(self, name: str, namespace: str) -> bool:
        if namespace and (name == namespace or name.startswith(namespace + ".")):
            return True
        return False

    def _fingerprint(
        self,
        name: str,
        info: dict[str, Any],
        source_file: Path,
        namespace: str,
    ) -> dict[str, Any]:
        source_path = source_file
        source_slice: str | None = None
        source_sha256: str | None = None
        start = info.get("sourceStart")
        end = info.get("sourceEnd")
        if start and end and source_path.exists():
            source_text = self.cache.read_text(source_path)
            source_slice = extract_position_slice(source_text, start, end)
            if source_slice is not None and source_slice.strip():
                source_sha256 = sha256_text(source_slice)

        expression_fingerprint = {
            "type": info.get("type"),
            "value": info.get("value"),
            "inductive": info.get("inductInfo"),
            "constructor": info.get("constructorInfo"),
            "recursor": info.get("recursorInfo"),
        }
        return {
            "name": name,
            "namespace": namespace,
            "source_path": str(source_path),
            "source_start": start,
            "source_end": end,
            "source_slice_sha256": source_sha256,
            "semantic_sha256": sha256_json(expression_fingerprint),
            "type_pp": ((info.get("type") or {}).get("pp") if isinstance(info.get("type"), dict) else None),
            "dependencies": sorted(
                {
                    dep
                    for dep in [
                        *(info.get("typeDependency") or []),
                        *(info.get("valueDependency") or []),
                    ]
                    if isinstance(dep, str)
                }
            ),
            "project_constant": self._is_project_constant(name, namespace),
        }

    def build_manifest(
        self,
        *,
        target_name: str,
        source_file: str | Path,
        project_root: str | Path | None = None,
    ) -> dict[str, Any]:
        source_path = Path(source_file).resolve()
        root = Path(project_root).resolve() if project_root else source_path.parent
        if hasattr(self.backend, "set_expression_ast"):
            self.backend.set_expression_ast(True)
        target_info = self.backend.inspect(target_name)
        if target_info.get("error"):
            raise DependencyAnalysisError(f"{target_name}: {target_info.get('desc')}")

        namespace = target_name.rsplit(".", 1)[0] if "." in target_name else ""
        fingerprints: dict[str, dict[str, Any]] = {}
        external_constants: set[str] = set()
        queue: list[str] = [target_name]
        visited: set[str] = set()
        slice_bytes = 0

        while queue:
            name = queue.pop(0)
            if name in visited:
                continue
            visited.add(name)
            info = target_info if name == target_name else self.backend.inspect(name)
            if info.get("error"):
                external_constants.add(name)
                continue
            fingerprint = self._fingerprint(name, info, source_path, namespace)
            fingerprints[name] = fingerprint
            if fingerprint["source_slice_sha256"]:
                start = info.get("sourceStart") or {}
                end = info.get("sourceEnd") or {}
                slice_bytes += max(0, int(end.get("column", 0)) - int(start.get("column", 0)))
            for dependency in fingerprint["dependencies"]:
                if dependency in visited:
                    continue
                if self._is_project_constant(dependency, namespace):
                    queue.append(dependency)
                else:
                    external_constants.add(dependency)

        project_declarations = [fp for fp in fingerprints.values() if fp["project_constant"]]
        project_declarations.sort(key=lambda item: item["name"])
        source_files: dict[str, dict[str, Any]] = {}
        for fingerprint in project_declarations:
            path = Path(fingerprint["source_path"])
            key = str(path)
            if key not in source_files:
                data = self.cache.read_bytes(path) if path.exists() else b""
                try:
                    relative = path.relative_to(root).as_posix()
                except ValueError:
                    relative = path.name
                source_files[key] = {
                    "path": str(path),
                    "relative_path": relative,
                    "sha256": sha256_bytes(data),
                    "size": len(data),
                    "declarations": [],
                }
            source_files[key]["declarations"].append(fingerprint["name"])

        target_expression = target_info.get("type") or {}
        return {
            "schema": MANIFEST_SCHEMA,
            "created_at": utc_now_iso(),
            "project_root": str(root),
            "seed_source": str(source_path),
            "seed_relative": source_path.relative_to(root).as_posix() if source_path.is_relative_to(root) else source_path.name,
            "target_declaration": target_name,
            "target_type_pp": target_expression.get("pp") if isinstance(target_expression, dict) else str(target_expression),
            "target_type_sexp": target_expression.get("sexp") if isinstance(target_expression, dict) else None,
            "toolchain": toolchain_info(),
            "source_files": list(source_files.values()),
            "declarations": project_declarations,
            "external_constants": sorted(external_constants),
            "metrics": {
                "project_declarations": len(project_declarations),
                "distinct_source_files": len(source_files),
                "external_constants": len(external_constants),
                "declaration_span_columns": slice_bytes,
                "file_cache": self.cache.stats(),
            },
        }


@dataclasses.dataclass
class VerificationReport:
    status: RecoveryStatus
    reasons: list[str] = dataclasses.field(default_factory=list)
    changed_declarations: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    missing_declarations: list[str] = dataclasses.field(default_factory=list)
    toolchain_match: bool | None = None
    compared_declarations: int = 0
    metrics: dict[str, Any] = dataclasses.field(default_factory=dict)
    checked_at: str = dataclasses.field(default_factory=utc_now_iso)
    legacy: bool = False

    def to_dict(self) -> dict[str, Any]:
        return jsonable(dataclasses.asdict(self))


def compare_manifests(old: dict[str, Any], current: dict[str, Any]) -> VerificationReport:
    old_declarations = {item["name"]: item for item in old.get("declarations", [])}
    current_declarations = {item["name"]: item for item in current.get("declarations", [])}
    changed: list[dict[str, Any]] = []
    missing: list[str] = []
    source_changed = False
    semantic_changed = False

    for name, old_fp in old_declarations.items():
        current_fp = current_declarations.get(name)
        if current_fp is None:
            missing.append(name)
            continue
        kinds: list[str] = []
        if old_fp.get("source_slice_sha256") != current_fp.get("source_slice_sha256"):
            kinds.append("source")
            source_changed = True
        if old_fp.get("semantic_sha256") != current_fp.get("semantic_sha256"):
            kinds.append("semantic")
            semantic_changed = True
        if kinds:
            changed.append({"name": name, "changes": kinds})

    old_toolchain = old.get("toolchain", {})
    current_toolchain = toolchain_info()
    toolchain_match = old_toolchain.get("lean_version") == current_toolchain.get("lean_version")
    reasons: list[str] = []
    status = RecoveryStatus.VERIFIED

    if missing:
        status = RecoveryStatus.NOT_FOUND
        reasons.append("one or more archived dependency declarations are missing")
    elif changed:
        status = RecoveryStatus.MISMATCH
        if source_changed:
            reasons.append("source slices of participating declarations changed")
        if semantic_changed:
            reasons.append("elaborated dependency fingerprints changed")
    elif not toolchain_match:
        status = RecoveryStatus.UNVERIFIED
        reasons.append("Lean toolchain version differs from the archive")
    else:
        reasons.append("declaration-level dependency fingerprints match the original obligation")

    return VerificationReport(
        status=status,
        reasons=reasons,
        changed_declarations=changed,
        missing_declarations=missing,
        toolchain_match=toolchain_match,
        compared_declarations=len(old_declarations),
        metrics=current.get("metrics", {}),
    )


@dataclasses.dataclass
class Restoration:
    record_id: str | None
    name: str | None
    status: RecoveryStatus
    report: VerificationReport
    local_state_id: int | None = None
    goals: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    backend: LeanBackend | None = None
    owns_backend: bool = False
    record_path: Path | None = None
    sentinel: list[int] = dataclasses.field(default_factory=list, repr=False)

    @property
    def usable(self) -> bool:
        return self.status == RecoveryStatus.VERIFIED

    def goal_state(self) -> GoalState:
        if self.local_state_id is None:
            raise RecoveryError("Restoration has no loaded local goal state")
        return GoalState.parse_inner(self.local_state_id, self.goals, [], self.sentinel)

    def close(self) -> None:
        if self.owns_backend and self.backend is not None:
            self.backend.close()

    def __enter__(self) -> "Restoration":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()

    def to_summary(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "name": self.name,
            "status": self.status.value,
            "local_state_id": self.local_state_id,
            "usable": self.usable,
            "goal_count": len(self.goals),
            "goals": [goal_summary(goal) for goal in self.goals],
            "report": self.report.to_dict(),
            "record_path": str(self.record_path) if self.record_path else None,
        }

    def to_dict(self) -> dict[str, Any]:
        return jsonable({**self.to_summary(), "raw_goals": self.goals})


@dataclasses.dataclass(frozen=True)
class RestoreSelection:
    name: str | None = None
    record_id: str | None = None
    record_path: str | Path | None = None
    project_root: str | Path | None = None


class GoalRecoveryService:
    def __init__(self, store: ArchiveStore | None = None, cache: SharedFileCache | None = None):
        self.store = store or ArchiveStore(Path.cwd() / ".pantograph-goal-archives")
        self.cache = cache or self.store.cache

    def archive(
        self,
        *,
        name: str,
        state: GoalState | int,
        target_declaration: str,
        source_file: str | Path,
        backend: LeanBackend,
        project_root: str | Path | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ArchiveRecord:
        state_id = state.state_id if isinstance(state, GoalState) else int(state)
        record_id = new_record_id()
        record_dir = self.store.record_directory(name, record_id)
        record_dir.mkdir(parents=True, exist_ok=True)
        native_path = record_dir / "goal.pickle"
        saved = backend.call("goal.save", {"id": state_id, "path": str(native_path)})
        if saved.get("error"):
            raise RecoveryError(f"goal.save failed: {saved}")

        printed = backend.call("goal.print", {"stateId": state_id, "goals": True})
        if printed.get("error"):
            raise RecoveryError(f"goal.print failed during archive: {printed}")
        goals = printed.get("goals", [])
        state_snapshot = {
            "source_state_id": state_id,
            "goals": [goal_summary(goal) for goal in goals],
        }

        analyzer = DependencyAnalyzer(backend, self.cache)
        manifest = analyzer.build_manifest(
            target_name=target_declaration,
            source_file=source_file,
            project_root=project_root,
        )
        root = Path(project_root).resolve() if project_root else Path(source_file).resolve().parent
        record = ArchiveRecord(
            record_id=record_id,
            name=name,
            created_at=utc_now_iso(),
            project_root=str(root),
            manifest=manifest,
            state_snapshot=state_snapshot,
            metadata=metadata or {},
        )
        self.store.write_record(record, state_snapshot)
        return record

    def _prepare_manifest_sources(self, record: ArchiveRecord, backend: LeanBackend) -> None:
        root = Path(record.project_root)
        for source_file in record.manifest.get("source_files", []):
            stored_path = Path(source_file["path"])
            path = stored_path if stored_path.exists() else root / source_file.get("relative_path", "")
            if path.exists():
                backend.process_source(path)

    def restore(
        self,
        *,
        name: str | None = None,
        record_id: str | None = None,
        record_path: str | Path | None = None,
        backend: LeanBackend | None = None,
        project_root: str | Path | None = None,
        prepare_sources: bool = True,
        verify_identity: bool = True,
    ) -> Restoration:
        record = self.store.resolve(record_id=record_id, name=name, record_path=record_path)
        owns_backend = backend is None
        if backend is None:
            root = Path(project_root or record.project_root)
            backend = ReplClient(root)

        report = VerificationReport(status=RecoveryStatus.UNVERIFIED)
        goals: list[dict[str, Any]] = []
        local_state_id: int | None = None
        try:
            if prepare_sources:
                self._prepare_manifest_sources(record, backend)

            if verify_identity:
                seed = Path(record.manifest.get("seed_source", record.project_root))
                if project_root is not None and not seed.exists():
                    seed_relative = record.manifest.get("seed_relative")
                    if seed_relative:
                        seed = Path(project_root) / seed_relative
                analyzer = DependencyAnalyzer(backend, self.cache)
                current_manifest = analyzer.build_manifest(
                    target_name=record.manifest["target_declaration"],
                    source_file=seed,
                    project_root=project_root or record.project_root,
                )
                report = compare_manifests(record.manifest, current_manifest)
                if hasattr(backend, "set_expression_ast"):
                    backend.set_expression_ast(False)

            loaded = backend.load_goal(record.native_path)
            if loaded.get("error"):
                report.status = RecoveryStatus.ERROR
                report.reasons.append(f"goal.load failed: {loaded.get('desc') or loaded}")
            else:
                local_state_id = int(loaded["id"])
                printed = backend.print_goals(local_state_id)
                if printed.get("error"):
                    report.status = RecoveryStatus.ERROR
                    report.reasons.append(f"goal.print failed: {printed.get('desc') or printed}")
                else:
                    goals = printed.get("goals", [])
                    if not verify_identity:
                        report = VerificationReport(
                            status=RecoveryStatus.UNVERIFIED,
                            reasons=["identity verification was not requested"],
                            legacy=False,
                        )
        except ArchiveNotFoundError:
            if owns_backend:
                backend.close()
            raise
        except LeanSourceError as exc:
            report = VerificationReport(
                status=RecoveryStatus.ERROR,
                reasons=[f"current Lean source failed to load: {exc}"],
            )
        except DependencyAnalysisError as exc:
            message = str(exc)
            status = RecoveryStatus.NOT_FOUND if "Symbol not found" in message else RecoveryStatus.ERROR
            report = VerificationReport(status=status, reasons=[message])
        except (LeanProcessError, OSError) as exc:
            report = VerificationReport(status=RecoveryStatus.ERROR, reasons=[str(exc)])

        return Restoration(
            record_id=record.record_id,
            name=record.name,
            status=report.status,
            report=report,
            local_state_id=local_state_id,
            goals=goals,
            backend=backend,
            owns_backend=owns_backend,
            record_path=record.record_path,
        )

    def restore_legacy(
        self,
        path: str | Path,
        *,
        backend: LeanBackend | None = None,
        project_root: str | Path | None = None,
    ) -> Restoration:
        legacy = read_legacy_record(path)
        owns_backend = backend is None
        if backend is None:
            backend = ReplClient(project_root or legacy.path.parent)

        report = VerificationReport(
            status=RecoveryStatus.UNVERIFIED,
            reasons=[
                "legacy Pantograph goal record has no dependency attestation",
                "opening it only proves that the pickle is readable, not that the obligation is unchanged",
                f"record_sha256={legacy.sha256}",
            ],
            legacy=True,
        )
        goals: list[dict[str, Any]] = []
        local_state_id: int | None = None
        try:
            loaded = backend.load_goal(legacy.path)
            if loaded.get("error"):
                report.status = RecoveryStatus.ERROR
                report.reasons.append(f"goal.load failed: {loaded.get('desc') or loaded}")
            else:
                local_state_id = int(loaded["id"])
                printed = backend.print_goals(local_state_id)
                if printed.get("error"):
                    report.status = RecoveryStatus.ERROR
                    report.reasons.append(f"goal.print failed: {printed.get('desc') or printed}")
                else:
                    goals = printed.get("goals", [])
        except (LeanProcessError, OSError, RecoveryError) as exc:
            report.status = RecoveryStatus.ERROR
            report.reasons.append(str(exc))

        return Restoration(
            record_id=None,
            name=legacy.path.name,
            status=report.status,
            report=report,
            local_state_id=local_state_id,
            goals=goals,
            backend=backend,
            owns_backend=owns_backend,
            record_path=legacy.path,
        )

    def restore_many(
        self,
        selections: Sequence[RestoreSelection | dict[str, Any]],
        *,
        max_workers: int = 2,
    ) -> list[dict[str, Any]]:
        normalized = [
            selection if isinstance(selection, RestoreSelection) else RestoreSelection(**selection)
            for selection in selections
        ]

        def run_one(selection: RestoreSelection) -> dict[str, Any]:
            record = self.store.resolve(
                record_id=selection.record_id,
                name=selection.name,
                record_path=selection.record_path,
            )
            root = Path(selection.project_root or record.project_root)
            client = ReplClient(root)
            try:
                restoration = self.restore(
                    name=selection.name,
                    record_id=selection.record_id,
                    record_path=selection.record_path,
                    backend=client,
                    project_root=selection.project_root,
                )
                return restoration.to_summary()
            finally:
                client.close()

        with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(normalized) or 1))) as executor:
            futures = [executor.submit(run_one, selection) for selection in normalized]
            return [future.result() for future in futures]


def build_cli() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Verify and restore archived Pantograph goals")
    subparsers = parser.add_subparsers(dest="command", required=True)

    verify = subparsers.add_parser("verify", help="Restore one record and verify its obligation")
    verify.add_argument("--store", type=Path, help="Archive store root")
    verify.add_argument("--record-id")
    verify.add_argument("--name")
    verify.add_argument("--record", type=Path, help="Path to record.json")
    verify.add_argument("--project", type=Path)
    verify.add_argument("--no-prepare-sources", action="store_true")

    legacy = subparsers.add_parser("legacy", help="Read an unattested legacy goal pickle")
    legacy.add_argument("path", type=Path)
    legacy.add_argument("--project", type=Path)

    parallel = subparsers.add_parser("parallel", help="Restore named records in separate processes")
    parallel.add_argument("--store", type=Path, required=True)
    parallel.add_argument("--record-id", action="append", default=[])
    parallel.add_argument("--name", action="append", default=[])
    parallel.add_argument("--workers", type=int, default=2)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_cli().parse_args(argv)
    if args.command == "legacy":
        service = GoalRecoveryService(ArchiveStore(Path.cwd() / ".pantograph-goal-archives"))
        with ReplClient(args.project or Path.cwd()) as backend:
            result = service.restore_legacy(args.path, backend=backend, project_root=args.project)
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return 0 if result.status in {RecoveryStatus.UNVERIFIED, RecoveryStatus.VERIFIED} else 5

    if args.command == "parallel":
        store = ArchiveStore(args.store)
        service = GoalRecoveryService(store)
        selections = [RestoreSelection(record_id=record_id) for record_id in args.record_id]
        selections.extend(RestoreSelection(name=name) for name in args.name)
        results = service.restore_many(selections, max_workers=args.workers)
        print(json.dumps(results, ensure_ascii=False, indent=2))
        if any(item["status"] == RecoveryStatus.MISMATCH.value for item in results):
            return 2
        if any(item["status"] in {RecoveryStatus.NOT_FOUND.value, RecoveryStatus.ERROR.value} for item in results):
            return 3
        return 0

    if args.record is not None and args.store is None:
        store_root = args.record.resolve().parents[3]
        store = ArchiveStore(store_root)
    else:
        store = ArchiveStore(args.store or Path.cwd() / ".pantograph-goal-archives")
    service = GoalRecoveryService(store)
    with ReplClient(args.project or Path.cwd()) as backend:
        result = service.restore(
            record_id=args.record_id,
            name=args.name,
            record_path=args.record,
            backend=backend,
            project_root=args.project,
            prepare_sources=not args.no_prepare_sources,
        )
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    if result.status == RecoveryStatus.VERIFIED:
        return 0
    if result.status == RecoveryStatus.MISMATCH:
        return 2
    if result.status == RecoveryStatus.NOT_FOUND:
        return 3
    return 4


if __name__ == "__main__":
    raise SystemExit(main())
