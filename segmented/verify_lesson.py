"""Re-open a built lesson directory and re-check every segment from evidence.

This never trusts the summary's pass/fail flags: it recomputes each
segment's sum and verdict from the stored, segment-owned inputs and
condition, and confirms that the stored proof-state evidence is internally
consistent (a proved segment has no Coq errors; a rejected active segment
carries a concrete ``_denied`` proof and a nonzero sum).
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Check:
    segment: int
    ok: bool
    detail: str


def verify(build_dir: Path) -> list[Check]:
    report = json.loads((build_dir / "lesson-report.json").read_text("utf-8"))
    evidence_dir = build_dir / "evidence"
    checks: list[Check] = []

    for record in report["segments"]:
        name = record["segment"]
        hash_value = record["content_hash"]
        evidence_file = evidence_dir / f"seg_{name}-{hash_value}.json"
        if not evidence_file.exists():
            checks.append(Check(name, False, "evidence file missing on disk"))
            continue
        stored = json.loads(evidence_file.read_text("utf-8"))

        # Recompute from the segment's own, stored inputs and condition.
        recomputed_sum = sum(stored["inputs"])
        recomputed_contrib = (
            recomputed_sum if stored["active"] else 0)
        recomputed_holds = (
            (not stored["active"]) or recomputed_sum == 0)

        problems = []
        if recomputed_sum != stored["computed_sum"]:
            problems.append("sum mismatch")
        if recomputed_contrib != stored["contribution"]:
            problems.append("contribution mismatch")
        if recomputed_holds != stored["holds"]:
            problems.append("holds flag mismatch")
        if recomputed_holds != stored["passes"]:
            problems.append("pass flag mismatch")
        if stored["condition"] != record["condition"]:
            problems.append("condition not attributable to this segment")

        joined = "\n".join(
            msg for sentence in stored["sentences"]
            for msg in sentence["messages"])
        codes = " ".join(sentence["code"] for sentence in stored["sentences"])
        if recomputed_holds and "Anomaly" in joined:
            problems.append("proved segment carries a prover anomaly")
        if (not recomputed_holds) and stored["active"]:
            if f"seg_{name}_denied" not in codes:
                problems.append("rejected segment lacks _denied proof")
            if recomputed_sum == 0:
                problems.append("rejected but sum is zero")

        checks.append(Check(
            name, not problems,
            "consistent" if not problems else "; ".join(problems)))
    return checks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_dir", type=Path)
    args = parser.parse_args()
    checks = verify(args.build_dir.resolve())
    for check in checks:
        status = "OK " if check.ok else "BAD"
        print(f"[{status}] segment {check.segment}: {check.detail}")
    failures = [c for c in checks if not c.ok]
    print(f"\n{len(checks) - len(failures)}/{len(checks)} segments verified")
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
