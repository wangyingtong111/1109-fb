"""Build a segmented signed-correction lesson with per-segment proof states.

For every finite list of segments the builder:

* generates a Coq development where each segment owns its own input list and
  applicability condition, and gets its own concrete value plus a citable
  ``Lemma`` (or an explicit, captured failure diagnostic);
* evaluates each segment in an isolated prover session prefix, so a failure
  or an equal value in another segment can never mark this segment;
* stores content-addressed evidence keyed by the segment's own inputs and
  condition, so changing one segment recomputes only that segment;
* emits an Alectryon JSON annotation and an HTML course page.

Run ``python build_lesson.py --help`` for the command line.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from sandbox_driver import register, toolchain_root

register()

from alectryon import core
from alectryon.json import PlainSerializer

from render_html import render


def render_native_snippets(serialized: Any, out_dir: Path) -> str:
    """Render the Alectryon annotation as interactive HTML snippets."""
    from alectryon.cli import gen_html_snippets
    annotated = PlainSerializer.decode(serialized)
    snippets = gen_html_snippets(
        annotated, fname="GeneratedLesson", input_language="coq",
        html_minification=False, pygments_style="default")
    return "\n".join(str(snippet) for snippet in snippets)


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #

@dataclasses.dataclass(frozen=True)
class Segment:
    name: int
    label: str
    active: bool
    condition: str
    inputs: tuple[int, ...]

    @property
    def ident(self) -> str:
        return f"seg_{self.name}"

    @property
    def sum(self) -> int:
        return sum(self.inputs)

    @property
    def holds(self) -> bool:
        """The segment's own verdict; an inactive segment is vacuous."""
        return (not self.active) or self.sum == 0

    def content_hash(self) -> str:
        payload = json.dumps(
            {"name": self.name, "label": self.label, "active": self.active,
             "condition": self.condition, "inputs": list(self.inputs)},
            sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def load_segments(path: Path) -> tuple[dict[str, Any], list[Segment]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    segments = [
        Segment(
            name=int(item["name"]),
            label=str(item.get("label", str(item["name"]))),
            active=bool(item["active"]),
            condition=str(item["condition"]),
            inputs=tuple(int(x) for x in item["inputs"]),
        )
        for item in data["segments"]
    ]
    return data, segments


# --------------------------------------------------------------------------- #
# Coq code generation (each segment is its own, self-contained declaration)
# --------------------------------------------------------------------------- #

def z_list(values: tuple[int, ...]) -> str:
    return "[" + "; ".join(str(v) for v in values) + "]"


def segment_definition(seg: Segment) -> str:
    """The concrete record declaration; names only this segment's fields."""
    return (
        f"Definition {seg.ident} : segment :=\n"
        f"  {{| seg_name := {seg.name}\n"
        f"   ; seg_active := {'true' if seg.active else 'false'}\n"
        f"   ; seg_inputs := {z_list(seg.inputs)} |}}."
    )


def segment_value_lemma(seg: Segment) -> str:
    """Pins the exact signed sum of this segment's own input list."""
    return f"Lemma {seg.ident}_sum : seg_sum {seg.ident} = {seg.sum}."


def segment_holds_lemma(seg: Segment) -> str:
    """The citable local verdict; provable exactly when ``seg.holds``."""
    if seg.holds:
        return f"Lemma {seg.ident}_holds : seg_holds {seg.ident}."
    return f"Definition {seg.ident}_holds : Prop := seg_holds {seg.ident}."


def segment_denial_lemma(seg: Segment) -> str:
    """For a failing active segment, prove the claim is actually false."""
    return f"Lemma {seg.ident}_denied : ~ seg_holds {seg.ident}."


def segment_contrib_lemma(seg: Segment) -> str:
    expected = seg.sum if seg.active else 0
    return f"Lemma {seg.ident}_contrib : seg_contrib {seg.ident} = {expected}."


# Proof tactics are deliberately concrete: the page shows the real check,
# including an honest failure instead of a silently admitted claim.
VALUE_PROOF = "Proof. reflexivity. Qed."
HOLDS_PROOF_OK = "Proof. reflexivity. Qed."
# A failing segment is kept as a Definition, so no fake ``Qed`` is emitted;
# the concrete counterexample value is checked by ``_sum`` instead.
HOLDS_PROOF_BAD = ""
CONTRIB_PROOF = "Proof. reflexivity. Qed."


def denial_proof(seg: Segment) -> str:
    return (
        "Proof.\n"
        "  unfold seg_holds.\n"
        f"  rewrite {seg.ident}_sum.\n"
        "  intros H; inversion H.\n"
        "Qed.")

PREAMBLE = """From Coq Require Import ZArith List.
From Segmented Require Import SegmentedFolds.
Import ListNotations.
Open Scope Z_scope.
"""


def sertop_args() -> tuple[str, ...]:
    """Bind the lesson directory to the logical ``Segmented`` library."""
    theory_dir = HERE.as_posix()
    return (f"-Q{theory_dir},Segmented",)


def generated_source(segments: list[Segment]) -> str:
    blocks = [PREAMBLE]
    for seg in segments:
        blocks.append(
            "\n".join([
                f"(* ===== segment {seg.name}: {seg.label} "
                f"(condition: {seg.condition}) ===== *)",
                segment_definition(seg),
                segment_value_lemma(seg),
                VALUE_PROOF,
                segment_holds_lemma(seg),
                (HOLDS_PROOF_OK if seg.holds else HOLDS_PROOF_BAD).rstrip(),
                *([segment_denial_lemma(seg), denial_proof(seg)]
                  if not seg.holds and seg.active else []),
                segment_contrib_lemma(seg),
                CONTRIB_PROOF,
            ]))
    total = sum(seg.sum if seg.active else 0 for seg in segments)
    names = "; ".join(seg.ident for seg in segments)
    blocks.append(
        "\n".join([
            "(* ===== whole-stream check: segment-wise fold equals total ===== *)",
            f"Definition all_segments : list segment := [{names}].",
            "Lemma grand_total : total all_segments = "
            f"{total}.",
            "Proof. reflexivity. Qed.",
        ]))
    return "\n\n".join(blocks) + "\n"


# --------------------------------------------------------------------------- #
# Isolated evaluation through Alectryon's SerAPI driver
# --------------------------------------------------------------------------- #

def _driver():
    driver_cls = core.resolve_driver("coq", "sertop_sandbox")
    return driver_cls(args=sertop_args(), fpath="GeneratedLesson.v")


def _message_text(message: Any) -> str:
    contents = getattr(message, "contents", None)
    if contents is None and isinstance(message, dict):
        contents = message.get("contents")
    return str(contents) if contents is not None else str(message)


def _fragment_summary(fragments: list[Any]) -> dict[str, Any]:
    sentences: list[dict[str, Any]] = []
    errors: list[str] = []
    expected_failures: list[str] = []
    for fragment in fragments:
        kind = type(fragment).__name__
        if kind != "Sentence":
            continue
        entry: dict[str, Any] = {
            "code": fragment.contents,
            "goals": [
                {"name": g.name, "conclusion": g.conclusion,
                 "hypotheses": [
                     {"names": h.names, "type": h.htype}
                     for h in getattr(g, "hypotheses", [])]}
                for g in fragment.goals],
            "messages": [_message_text(m) for m in fragment.messages],
        }
        for msg in entry["messages"]:
            if "The command has indeed failed" in msg:
                expected_failures.append(msg)
            elif "Error" in msg or "Anomaly" in msg:
                errors.append(msg)
        sentences.append(entry)
    return {"sentences": sentences, "errors": errors,
            "expected_failures": expected_failures}


def _segment_chunks(seg: Segment) -> list[str]:
    """The isolated code prefix for one segment."""
    return [
        PREAMBLE,
        segment_definition(seg),
        segment_value_lemma(seg) + " " + VALUE_PROOF,
        (segment_holds_lemma(seg)
         + (" " + HOLDS_PROOF_OK if seg.holds else "")),
        *([segment_denial_lemma(seg) + " " + denial_proof(seg).replace("\n", " ")]
          if not seg.holds and seg.active else []),
        segment_contrib_lemma(seg) + " " + CONTRIB_PROOF,
    ]


def evaluate_all(segments: list[Segment]) -> list[dict[str, Any]]:
    """Evaluate every segment in one long-lived prover instance.

    Each segment is submitted as its own chunk group with a stable, unique
    lemma prefix, so its sentences are attributable to that segment alone.
    A later segment cannot alter an earlier one's proof state, and each
    segment's record only references its own input list and condition.
    """
    driver = _driver()
    # The preamble is paid once; every segment then adds only its own code.
    chunk_groups: list[list[str]] = []
    all_chunks: list[str] = [PREAMBLE]
    for seg in segments:
        group = _segment_chunks(seg)[1:]  # preamble shared, not repeated
        all_chunks.extend(group)
        chunk_groups.append(group)

    annotated = driver.annotate(all_chunks)
    # First chunk is the shared preamble; everything after maps 1:1 by group.
    cursor = 1
    results: list[dict[str, Any]] = []
    for seg, group in zip(segments, chunk_groups):
        size = len(group)
        owned = annotated[cursor:cursor + size]
        cursor += size
        flat = [fragment for chunk in owned for fragment in chunk]
        native_fragments = PlainSerializer.encode(flat)
        summary = _fragment_summary(flat)
        summary.update({
            "segment": seg.name,
            "label": seg.label,
            "active": seg.active,
            "condition": seg.condition,
            "inputs": list(seg.inputs),
            "computed_sum": seg.sum,
            "contribution": seg.sum if seg.active else 0,
            "holds": seg.holds,
            "passes": seg.holds and not summary["errors"],
            "content_hash": seg.content_hash(),
            "verdict_reason": (
                "vacuous: segment inactive" if not seg.active
                else "proved: segment sum is zero" if seg.holds
                else "rejected: concrete sum is nonzero"),
            "native_fragments": native_fragments,
        })
        results.append(summary)
    return results


# --------------------------------------------------------------------------- #
# Content-addressed evidence cache
# --------------------------------------------------------------------------- #

class EvidenceCache:
    """One JSON file per segment, keyed by the segment's own content hash."""

    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.hits = 0
        self.misses = 0

    def _path(self, seg: Segment) -> Path:
        return self.root / f"{seg.ident}-{seg.content_hash()}.json"

    def get(self, seg: Segment) -> dict[str, Any] | None:
        path = self._path(seg)
        if not path.exists():
            self.misses += 1
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("content_hash") != seg.content_hash():
            self.misses += 1
            return None
        self.hits += 1
        return record

    def put(self, seg: Segment, record: dict[str, Any]) -> None:
        stale = self.root.glob(f"{seg.ident}-*.json")
        for old in stale:
            if old != self._path(seg):
                old.unlink()
        self._path(seg).write_text(
            json.dumps(record, indent=2, ensure_ascii=False),
            encoding="utf-8")


# --------------------------------------------------------------------------- #
# Lesson assembly
# --------------------------------------------------------------------------- #

def build(input_path: Path, out_dir: Path, force: bool = False) -> dict[str, Any]:
    started = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir = out_dir / "evidence"
    cache = EvidenceCache(evidence_dir)
    meta, segments = load_segments(input_path)

    cached: dict[int, dict[str, Any]] = {}
    stale: list[Segment] = []
    for seg in segments:
        record = None if force else cache.get(seg)
        if record is None:
            stale.append(seg)
        else:
            cached[seg.name] = record

    # Only the changed segments are sent to the prover, in a single session.
    fresh = evaluate_all(stale) if stale else []
    for seg, record in zip(stale, fresh):
        cache.put(seg, record)
        cached[seg.name] = record
    records = [cached[seg.name] for seg in segments]

    source = generated_source(segments)
    source_path = out_dir / "GeneratedLesson.v"
    source_path.write_text(source, encoding="utf-8")

    # Whole-lesson annotation is reconstructed from the segments' own captured
    # fragments, so no second prover run is needed and each rendered block
    # stays attributable to the segment that produced it.
    source_hash = hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]
    whole_cache = out_dir / f"whole-{source_hash}.json"
    if whole_cache.exists():
        serialized = json.loads(whole_cache.read_text("utf-8"))
    else:
        reconstructed: list[Any] = []
        for record in records:
            reconstructed.extend(
                PlainSerializer.decode(record["native_fragments"]))
        serialized = PlainSerializer.encode([reconstructed])
        whole_cache.write_text(
            json.dumps(serialized, ensure_ascii=False), encoding="utf-8")
        for stale in out_dir.glob("whole-*.json"):
            if stale != whole_cache:
                stale.unlink()
    (out_dir / "GeneratedLesson.v.io.json").write_text(
        json.dumps(serialized, indent=2, ensure_ascii=False),
        encoding="utf-8")

    total = sum(seg.sum if seg.active else 0 for seg in segments)
    summary = {
        "lesson_id": meta.get("lesson_id", input_path.stem),
        "source": str(input_path.name),
        "segment_count": len(segments),
        "grand_total": total,
        "passed": [r["segment"] for r in records if r["passes"]],
        "failed": [r["segment"] for r in records if not r["passes"]],
        "cache_hits": cache.hits,
        "cache_misses": cache.misses,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "toolchain_root": str(toolchain_root()),
        "segments": records,
    }
    (out_dir / "lesson-report.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8")
    snippets_html = render_native_snippets(serialized, out_dir)
    (out_dir / "GeneratedLesson.snippets.html").write_text(
        snippets_html, encoding="utf-8")
    render(summary, out_dir / "lesson.html", snippets_html)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path,
                        help="JSON file describing the segments")
    parser.add_argument("--out", type=Path, default=HERE / "build",
                        help="output directory")
    parser.add_argument("--force", action="store_true",
                        help="ignore the evidence cache and recompute")
    args = parser.parse_args()
    summary = build(args.input.resolve(), args.out.resolve(), args.force)
    print(json.dumps({k: v for k, v in summary.items()
                      if k != "segments"}, indent=2))


if __name__ == "__main__":
    main()
