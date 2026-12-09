"""Real Lean kernel runners for bounded witness certificates.

Two transports are provided:

- :class:`LeanCertificateRunner` invokes the standalone ``lean`` executable on
  a generated certificate file.  Successful processes produce durable
  certificates whose ``proof_source`` can be replayed later.
- :class:`LeanLSPCertificateRunner` drives the same certificate protocol
  through :class:`leanclient.LeanLSPClient`, matching an interactive Lean
  session.

Neither transport treats an executable ``#eval`` result as a kernel verdict.
Candidate scans are separately returned as observations.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any
import uuid

from ..client import LeanLSPClient
from .certificates import Certificate, CertificateLedger
from .search import CheckRequest, CheckVerdict
from .types import CandidateObservation, CheckOutcome, PredicateQuery


def certificate_id(query: PredicateQuery, request: CheckRequest) -> str:
    if request.kind == "point_failure":
        identity = f"point_fails:{request.value}"
    elif request.interval is not None:
        identity = (
            f"interval_holds:{request.interval.start}:{request.interval.end}"
        )
    else:
        identity = request.kind
    import hashlib

    digest = hashlib.sha256(
        f"{query.context_key}:{identity}".encode("utf-8")
    ).hexdigest()[:16]
    return f"cert_{digest}"


def render_interval_source(
    query: PredicateQuery, interval: Any, cert_id: str
) -> str:
    width = interval.width
    shifted_name = f"{cert_id}_shifted"
    if query.predicate_kind == "bool":
        shifted_statement = (
            f"(List.range {width}).all "
            f"(fun k => {query.predicate} ({interval.start} + k)) = true"
        )
        shifted_proof = "by decide"
        cover_statement = (
            f"theorem {cert_id} : "
            f"∀ n, {interval.start} ≤ n → n ≤ {interval.end} → "
            f"{query.predicate} n = true := by"
        )
        cover_body = f"""  intro n hlo hhi
  have hk : n - {interval.start} < {width} := by omega
  have hmem : n - {interval.start} ∈ List.range {width} :=
    List.mem_range.mpr hk
  have hall := List.all_eq_true.mp {shifted_name} (n - {interval.start}) hmem
  have hn : {interval.start} + (n - {interval.start}) = n := by omega
  rw [hn] at hall
  exact hall"""
    else:
        shifted_statement = (
            f"∀ k, k < {width} → "
            f"{query.predicate} ({interval.start} + k)"
        )
        shifted_proof = "by decide"
        cover_statement = (
            f"theorem {cert_id} : "
            f"∀ n, {interval.start} ≤ n → n ≤ {interval.end} → "
            f"{query.predicate} n := by"
        )
        cover_body = f"""  intro n hlo hhi
  have hk : n - {interval.start} < {width} := by omega
  have h := {shifted_name} (n - {interval.start}) hk
  have hn : {interval.start} + (n - {interval.start}) = n := by omega
  rw [hn] at h
  exact h"""

    return f"""theorem {shifted_name} : {shifted_statement} := {shifted_proof}

{cover_statement}
{cover_body}
"""


def render_point_failure_source(
    query: PredicateQuery, value: int, cert_id: str
) -> str:
    if query.predicate_kind == "bool":
        statement = f"{query.predicate} {value} = false"
    else:
        statement = f"¬ ({query.predicate} {value})"
    return f"theorem {cert_id} : {statement} := by decide\n"


def render_certificate_source(
    query: PredicateQuery, request: CheckRequest
) -> tuple[str, str, str]:
    cert_id = certificate_id(query, request)
    context = query.context_declarations.rstrip()
    if request.kind == "point_failure":
        proof = render_point_failure_source(query, request.value or 0, cert_id)
    else:
        if request.interval is None:
            raise ValueError("interval request requires an interval")
        proof = render_interval_source(query, request.interval, cert_id)
    source = f"{context}\n\n{proof}" if context else proof
    statement = (
        f"point failure at {request.value}"
        if request.kind == "point_failure"
        else f"interval holds {request.interval}"
    )
    return source, statement, proof


def _contains_false_decide(output: str) -> bool:
    return "proved that the proposition" in output and "is false" in output


def _compact_errors(output: str, limit: int = 4000) -> str:
    lines = [line for line in output.splitlines() if "error:" in line or "error " in line]
    message = "\n".join(lines[-20:]) if lines else output[-limit:]
    return message[-limit:]


class LeanCertificateRunner:
    """Run generated certificate files with the standalone Lean kernel."""

    def __init__(
        self,
        project_dir: str | Path | None = None,
        *,
        lean_executable: str | Path | None = None,
        timeout_seconds: float = 45.0,
        keep_project: bool = False,
    ) -> None:
        self.owns_project = project_dir is None
        if project_dir is not None:
            self.project_dir = Path(project_dir)
        else:
            self.project_dir = (
                Path(tempfile.gettempdir())
                / "leanclient-counterexample"
                / uuid.uuid4().hex
            )
        self.project_dir.mkdir(parents=True, exist_ok=True)
        self.lean_executable = str(
            lean_executable or shutil.which("lean") or "lean"
        )
        self.timeout_seconds = timeout_seconds
        self.keep_project = keep_project
        self.interactions = 0
        self.lean_version = self._detect_version()
        lakefile = self.project_dir / "lakefile.toml"
        if not lakefile.exists():
            lakefile.write_text('name = "WitnessCertificate"\n', encoding="utf-8")
        self.certificate_path = self.project_dir / "Certificate.lean"

    def _detect_version(self) -> str | None:
        try:
            result = subprocess.run(
                [self.lean_executable, "--version"],
                capture_output=True,
                text=True,
                timeout=10,
                encoding="utf-8",
                errors="replace",
            )
            return (result.stdout or result.stderr).strip().splitlines()[0]
        except Exception:
            return None

    def run_source(
        self, source: str, filename: str = "Certificate.lean"
    ) -> subprocess.CompletedProcess[str]:
        path = self.project_dir / filename
        path.write_text(source, encoding="utf-8")
        return subprocess.run(
            [self.lean_executable, str(path)],
            cwd=str(self.project_dir),
            capture_output=True,
            text=True,
            timeout=self.timeout_seconds,
            encoding="utf-8",
            errors="replace",
        )

    def check(
        self, query: PredicateQuery, request: CheckRequest
    ) -> CheckVerdict:
        self.interactions += 1
        cert_id = certificate_id(query, request)
        source, statement, proof = render_certificate_source(query, request)
        try:
            result = self.run_source(source)
        except subprocess.TimeoutExpired as exc:
            return CheckVerdict(
                CheckOutcome.UNKNOWN,
                message=f"Lean kernel timed out after {self.timeout_seconds}s: {exc}",
            )
        except OSError as exc:
            return CheckVerdict(
                CheckOutcome.UNKNOWN,
                message=f"could not start Lean executable: {exc}",
            )

        output = f"{result.stdout or ''}\n{result.stderr or ''}"
        evidence: dict[str, Any] = {
            "transport": "lean-subprocess",
            "returncode": result.returncode,
            "stdout": (result.stdout or "")[-2000:],
            "stderr": (result.stderr or "")[-4000:],
            "lean_version": self.lean_version,
            "certificate_source": source,
        }

        if result.returncode == 0:
            kind = (
                "point_fails"
                if request.kind == "point_failure"
                else "interval_holds"
            )
            certificate = Certificate(
                certificate_id=cert_id,
                context_key=query.context_key,
                kind=kind,
                statement=statement,
                proof_source=proof,
                interval=request.interval,
                value=request.value,
                runner="lean-kernel",
                evidence=evidence,
            )
            outcome = (
                CheckOutcome.FAILS
                if request.kind == "point_failure"
                else CheckOutcome.HOLDS
            )
            return CheckVerdict(outcome, certificate)

        if _contains_false_decide(output):
            if request.kind == "interval_holds":
                return CheckVerdict(
                    CheckOutcome.FAILS,
                    message="Lean decide rejected the universal interval claim as false",
                )
            return CheckVerdict(
                CheckOutcome.HOLDS,
                message="Lean decide rejected the asserted point violation as false",
            )

        return CheckVerdict(
            CheckOutcome.UNKNOWN,
            message=_compact_errors(output),
        )

    def scan_candidates(
        self,
        query: PredicateQuery,
        *,
        direction: str = "ascending",
    ) -> list[CandidateObservation]:
        if query.predicate_kind != "bool":
            raise ValueError("executable candidate scan requires a Bool predicate")
        if not query.scope.intervals:
            return []

        list_literals = ", ".join(
            f"(List.range {interval.end + 1}).drop {interval.start}"
            for interval in query.scope.intervals
        )
        finder = "find?" if direction == "ascending" else "reverse.find?"
        source = f"""{query.context_declarations.rstrip()}

def __witness_segments : List Nat := [{list_literals}].flatten
#eval __witness_segments.{finder} (fun n => {query.predicate} n == false)
"""
        try:
            result = self.run_source(source, filename="Scan.lean")
        except (subprocess.TimeoutExpired, OSError) as exc:
            return [
                CandidateObservation(
                    value=-1,
                    source="lean_eval_error",
                    direction=direction,
                    detail=str(exc),
                )
            ]

        output = f"{result.stdout or ''}\n{result.stderr or ''}"
        match = re.search(r"some\s+(\d+)", output)
        if not match:
            return []
        return [
            CandidateObservation(
                value=int(match.group(1)),
                source="lean_eval",
                direction=direction,
                detail=f"Lean #{finder} observation; not a kernel certificate",
            )
        ]

    def close(self) -> None:
        if self.owns_project and not self.keep_project:
            shutil.rmtree(self.project_dir, ignore_errors=True)

    def __enter__(self) -> "LeanCertificateRunner":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


class LeanLSPCertificateRunner:
    """Certificate runner backed by a persistent ``leanclient`` LSP session."""

    def __init__(
        self,
        project_dir: str | Path | None = None,
        *,
        client: LeanLSPClient | None = None,
        diagnostics_timeout: float = 20.0,
        close_client: bool = False,
    ) -> None:
        self.client = client
        self.owns_client = client is None
        if client is None:
            self.project_dir = (
                Path(project_dir)
                if project_dir is not None
                else Path(tempfile.gettempdir())
                / "leanclient-counterexample"
                / f"lsp-{uuid.uuid4().hex}"
            )
            self.project_dir.mkdir(parents=True, exist_ok=True)
            lakefile = self.project_dir / "lakefile.toml"
            if not lakefile.exists():
                lakefile.write_text('name = "WitnessCertificate"\n', encoding="utf-8")
            self.client = LeanLSPClient(
                str(self.project_dir), prevent_cache_get=True
            )
        else:
            self.project_dir = Path(client.project_path)

        self.file_name = "Certificate.lean"
        self.file_path = self.project_dir / self.file_name
        self.file_path.write_text("-- witness certificate session\n", encoding="utf-8")
        self.file_client = self.client.create_file_client(self.file_name)
        self.file_client.open_file(dependency_build_mode="never")
        self.diagnostics_timeout = diagnostics_timeout
        self.close_client = close_client
        self.interactions = 0

    def _diagnostic_text(self, diagnostics: list[dict[str, Any]]) -> str:
        return "\n".join(str(item.get("message", "")) for item in diagnostics)

    def check(
        self, query: PredicateQuery, request: CheckRequest
    ) -> CheckVerdict:
        self.interactions += 1
        cert_id = certificate_id(query, request)
        source, statement, proof = render_certificate_source(query, request)
        self.file_path.write_text(source, encoding="utf-8")
        self.file_client.update_file_content(source)
        diagnostics_result = self.file_client.get_diagnostics(
            inactivity_timeout=self.diagnostics_timeout
        )
        diagnostics = list(diagnostics_result.diagnostics)
        errors = [item for item in diagnostics if item.get("severity") == 1]
        text = self._diagnostic_text(diagnostics)
        evidence = {
            "transport": "lean-lsp",
            "success": diagnostics_result.success,
            "timed_out": diagnostics_result.timed_out,
            "diagnostics": diagnostics[-20:],
            "certificate_source": source,
        }

        if diagnostics_result.success and not errors and not diagnostics_result.timed_out:
            kind = (
                "point_fails"
                if request.kind == "point_failure"
                else "interval_holds"
            )
            certificate = Certificate(
                certificate_id=cert_id,
                context_key=query.context_key,
                kind=kind,
                statement=statement,
                proof_source=proof,
                interval=request.interval,
                value=request.value,
                runner="lean-lsp-kernel",
                evidence=evidence,
            )
            outcome = (
                CheckOutcome.FAILS
                if request.kind == "point_failure"
                else CheckOutcome.HOLDS
            )
            return CheckVerdict(outcome, certificate)

        if _contains_false_decide(text):
            if request.kind == "interval_holds":
                return CheckVerdict(
                    CheckOutcome.FAILS,
                    message="LSP/kernel rejected universal interval claim as false",
                )
            return CheckVerdict(
                CheckOutcome.HOLDS,
                message="LSP/kernel rejected asserted point violation as false",
            )

        return CheckVerdict(
            CheckOutcome.UNKNOWN,
            message=text[-4000:]
            or f"diagnostics timed out: {diagnostics_result.timed_out}",
        )

    def scan_candidates(
        self,
        query: PredicateQuery,
        *,
        direction: str = "ascending",
    ) -> list[CandidateObservation]:
        if query.predicate_kind != "bool":
            raise ValueError("executable candidate scan requires a Bool predicate")
        if not query.scope.intervals:
            return []

        list_literals = ", ".join(
            f"(List.range {interval.end + 1}).drop {interval.start}"
            for interval in query.scope.intervals
        )
        finder = "find?" if direction == "ascending" else "reverse.find?"
        source = f"""{query.context_declarations.rstrip()}

def __witness_segments : List Nat := [{list_literals}].flatten
#eval __witness_segments.{finder} (fun n => {query.predicate} n == false)
"""
        self.file_path.write_text(source, encoding="utf-8")
        self.file_client.update_file_content(source)
        result = self.file_client.get_diagnostics(
            inactivity_timeout=self.diagnostics_timeout
        )
        text = self._diagnostic_text(list(result.diagnostics))
        match = re.search(r"some\s+(\d+)", text)
        if not match:
            return []
        return [
            CandidateObservation(
                value=int(match.group(1)),
                source="lean_lsp_eval",
                direction=direction,
                detail="Lean LSP #eval observation; not a kernel certificate",
            )
        ]

    def close(self) -> None:
        if self.owns_client or self.close_client:
            self.client.close()

    def __enter__(self) -> "LeanLSPCertificateRunner":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


def replay_ledger(
    ledger_path: str | Path,
    *,
    context_key: str | None = None,
    output_dir: str | Path | None = None,
    lean_executable: str | Path | None = None,
    timeout_seconds: float = 60.0,
) -> list[dict[str, Any]]:
    """Replay every context (or one context) from a persistent ledger."""
    ledger = CertificateLedger(ledger_path)
    keys = [context_key] if context_key is not None else list(ledger.contexts)
    output_root = Path(output_dir) if output_dir is not None else ledger.path.parent / "replay"
    output_root.mkdir(parents=True, exist_ok=True)

    reports: list[dict[str, Any]] = []
    runner = LeanCertificateRunner(
        project_dir=output_root,
        lean_executable=lean_executable,
        timeout_seconds=timeout_seconds,
        keep_project=True,
    )
    try:
        for key in keys:
            source = ledger.export_replay_source(key)
            filename = f"replay-{key}.lean"
            result = runner.run_source(source, filename=filename)
            reports.append(
                {
                    "context_key": key,
                    "file": str(output_root / filename),
                    "returncode": result.returncode,
                    "stdout": result.stdout[-4000:],
                    "stderr": result.stderr[-4000:],
                    "replayed": result.returncode == 0,
                }
            )
    finally:
        runner.close()
    return reports


def result_to_json(result: Any) -> str:
    return json.dumps(result.to_dict(), ensure_ascii=False, indent=2)
