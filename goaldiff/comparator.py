"""High-level entry point: extract obligations with two real Coq backends and
produce a comparable explanation of whether each proof step's obligations
actually changed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .backends.sercomp_backend import CompileResult, verify_source
from .backends.sertop_backend import NARROW, WIDE, SertopProfile, extract
from .core.obligations import BackendResult, StepDiff, diff_results


@dataclass
class ComparisonReport:
    left: BackendResult
    right: BackendResult
    diffs: List[StepDiff]
    compile_left: Optional[CompileResult] = None
    compile_right: Optional[CompileResult] = None

    def counts(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for d in self.diffs:
            out[d.status] = out.get(d.status, 0) + 1
        return out

    def to_json(self) -> Dict[str, Any]:
        return {
            "backends": {
                "left": _backend_json(self.left),
                "right": _backend_json(self.right),
            },
            "summary": self.counts(),
            "aligned": _diffs_json(self.diffs),
            "compilation": {
                "left": _compile_json(self.compile_left),
                "right": _compile_json(self.compile_right),
            },
        }


def compare(chunks: Sequence[str],
            left_profile: SertopProfile = WIDE,
            right_profile: SertopProfile = NARROW,
            fpath: str = "input.v",
            sertop_args: Sequence[str] = ()) -> ComparisonReport:
    """Extract with both sertop profiles and diff the obligation fingerprints.

    Each backend runs independently; if one only completes part of the query,
    its ``BackendResult`` keeps the steps it did confirm and records the error,
    while the diff marks the unaligned tail explicitly.
    """
    left = extract(chunks, left_profile, fpath=fpath,
                   sertop_args=sertop_args)
    right = extract(chunks, right_profile, fpath=fpath,
                    sertop_args=sertop_args)
    return ComparisonReport(left, right, diff_results(left, right))


def compare_and_compile(chunks: Sequence[str], source: str, workdir: Path,
                        name: str = "check.v",
                        load_paths: Sequence[str] = (),
                        fpath: str = "input.v",
                        sertop_args: Sequence[str] = (),
                        timeout: float = 120.0) -> ComparisonReport:
    """Compare the two extraction backends and independently compile the same
    completed lemma with ``sercomp``, once per backend's working directory.
    """
    report = compare(chunks, fpath=fpath, sertop_args=sertop_args)
    report.compile_left = verify_source(
        source, workdir / "left", name, load_paths, timeout)
    report.compile_right = verify_source(
        source, workdir / "right", name, load_paths, timeout)
    return report


def _backend_json(result: BackendResult) -> Dict[str, Any]:
    return {
        "backend": result.backend,
        "ok": result.ok,
        "error": result.error,
        "steps": [
            {
                "sentence_index": step.sentence_index,
                "sentence": step.sentence,
                "obligation_count": len(step.obligations),
                "obligations": [
                    {
                        "index": ob.index,
                        "goal_name": ob.goal_name,
                        "conclusion": ob.raw_conclusion,
                        "hypotheses": [
                            {"names": list(names), "body": body, "type": htype}
                            for (names, body, htype) in ob.raw_hypotheses
                        ],
                        "fingerprint": _jsonable(ob.fingerprint),
                    }
                    for ob in step.obligations
                ],
            }
            for step in result.steps
        ],
    }


def _diffs_json(diffs: List[StepDiff]) -> List[Dict[str, Any]]:
    return [
        {
            "sentence_index": d.sentence_index,
            "status": d.status,
            "left_sentence": d.left_sentence,
            "right_sentence": d.right_sentence,
            "detail": d.detail,
            "left_fingerprint": _jsonable(d.left.fingerprint)
            if d.left else None,
            "right_fingerprint": _jsonable(d.right.fingerprint)
            if d.right else None,
        }
        for d in diffs
    ]


def _compile_json(result: Optional[CompileResult]) -> Optional[Dict[str, Any]]:
    if result is None:
        return None
    return {
        "ok": result.ok,
        "returncode": result.returncode,
        "error_summary": result.error_summary,
    }


def _jsonable(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value
