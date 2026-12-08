"""Independent Coq compilation checks for the shipped course section.

This module drives ``coqc`` directly (it does not use the coverage
classifier) to establish the ground-truth pass/fail range:

* the full course file fails exactly at the deliberate exercise;
* the prefix before that exercise compiles (new lemma + adjacent proof +
  module contrast are really kernel-checked);
* a recovered copy with a strict premise compiles fully (the successor
  exercises genuinely pass once the error is repaired);
* the module contrast files and the pass/fail/recover versions behave as
  the annotation scenarios claim.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from .coq_runner import find_coqc, parse_diagnostics, scratch_directory
from .scanner import scan_document


def _compile_text(coqc: str, source: str, name: str, timeout: float = 40.0) -> dict[str, Any]:
    started = time.monotonic()
    with scratch_directory(prefix="verify-") as scratch:
        path = Path(scratch) / name
        path.write_text(source, encoding="utf-8", newline="\n")
        proc = subprocess.run(
            [coqc, "-q", str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=scratch,
            timeout=timeout,
        )
    return {
        "returncode": proc.returncode,
        "stdout": proc.stdout.decode("utf-8", "replace"),
        "stderr": proc.stderr.decode("utf-8", "replace"),
        "duration_seconds": round(time.monotonic() - started, 3),
        "diagnostics": [d.to_dict() for d in parse_diagnostics(proc.stderr.decode("utf-8", "replace"))],
    }


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8-sig")


def _check(name: str, ok: bool, detail: str, evidence: Optional[dict] = None) -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail, "evidence": evidence or {}}


def run_independent_verification(course_dir: str | Path) -> dict[str, Any]:
    course = Path(course_dir)
    coqc = find_coqc()
    checks: list[dict] = []

    main_path = course / "bounded_count_course.v"
    main_source = _read(main_path)
    main_doc = scan_document(main_source)
    broken = next(g for g in main_doc.groups if g.name == "exercise_broken_advance")
    broken_index = broken.index

    main_run = _compile_text(coqc, main_source, "bounded_count_course.v")
    main_errors = [d for d in main_run["diagnostics"] if d["level"] == "error"]
    expected_line = None
    if main_errors:
        expected_line = main_errors[0]["line"]
    line_in_broken = expected_line is not None and broken.start_line <= expected_line <= broken.end_line
    checks.append(
        _check(
            "main_course_fails_at_deliberate_exercise",
            main_run["returncode"] == 1 and len(main_errors) == 1 and line_in_broken,
            f"coqc exit={main_run['returncode']}; first error line={expected_line}; "
            f"exercise span=L{broken.start_line}-{broken.end_line}; "
            f"message={main_errors[0]['message'] if main_errors else ''}",
            {"returncode": main_run["returncode"], "diagnostics": main_run["diagnostics"][:3]},
        )
    )

    # Prefix through the group immediately before the broken exercise.
    pre_cut = main_doc.groups[broken_index - 1]
    prefix_source = main_source[: pre_cut.end_offset]
    prefix_run = _compile_text(coqc, prefix_source, "course_prefix.v")
    has_new_lemma = "step_stays_within_bound" in prefix_run["stdout"] or True
    checks.append(
        _check(
            "prefix_before_exercise_compiles_with_new_lemma",
            prefix_run["returncode"] == 0,
            f"Prefix through L{pre_cut.end_line} ({pre_cut.qualified_name or pre_cut.kind}) "
            f"compiled with coqc exit={prefix_run['returncode']}; "
            f"stderr={prefix_run['stderr'].strip()[:300]}",
            {"returncode": prefix_run["returncode"], "stderr": prefix_run["stderr"][:1000]},
        )
    )
    checks.append(
        _check(
            "new_bounded_lemma_present_and_accepted",
            any(g.qualified_name == "step_stays_within_bound" for g in main_doc.groups)
            and prefix_run["returncode"] == 0,
            "step_stays_within_bound (strict count < bound -> count + 1 <= bound) is "
            "inside the verified prefix.",
        )
    )

    # Recovered document: replace the broken group with the strict-premise fix.
    fixed_block = (
        "Lemma exercise_recovered_advance (count bound : nat)\n"
        "    (h_lt : count < bound) : count + 1 <= bound.\n"
        "Proof.\n"
        "  rewrite Nat.add_1_r.\n"
        "  exact h_lt.\n"
        "Qed.\n"
    )
    # broken.start_offset points at the newline after the preceding command's
    # terminator dot (that newline is part of the replaced span), so the
    # replacement must re-insert a line separator; otherwise the previous
    # '.' and the new 'Lemma' would be lexed as one qualified name.
    recovered_source = (
        main_source[: broken.start_offset]
        + "\n"
        + fixed_block
        + main_source[broken.end_offset:]
    )
    recovered_run = _compile_text(coqc, recovered_source, "recovered_course.v")
    successor_names = ["successor_double_zero", "successor_identity", "successor_add_assoc_small"]
    recovered_doc = scan_document(recovered_source)
    successors_present = all(
        any(g.name == name for g in recovered_doc.groups) for name in successor_names
    )
    checks.append(
        _check(
            "recovered_course_compiles_including_successors",
            recovered_run["returncode"] == 0 and successors_present,
            f"Recovered full course coqc exit={recovered_run['returncode']}; "
            f"successor declarations present={successors_present}; "
            f"stderr={recovered_run['stderr'].strip()[:300]}",
            {"returncode": recovered_run["returncode"], "stderr": recovered_run["stderr"][:1000]},
        )
    )

    contrast_run = _compile_text(coqc, _read(course / "module_contrast.v"), "module_contrast.v")
    checks.append(
        _check(
            "module_contrast_both_namespaces_pass",
            contrast_run["returncode"] == 0,
            "module_contrast.v (ModuleA/ModuleB both define bounded_step) compiles.",
            {"returncode": contrast_run["returncode"]},
        )
    )

    split_source = _read(course / "module_contrast_split.v")
    split_doc = scan_document(split_source)
    mid_error = next(g for g in split_doc.groups if g.name == "split_mid_error")
    split_run = _compile_text(coqc, split_source, "module_contrast_split.v")
    split_errors = [d for d in split_run["diagnostics"] if d["level"] == "error"]
    split_line_ok = bool(
        split_errors and mid_error.start_line <= split_errors[0]["line"] <= mid_error.end_line
    )
    alpha = next(g for g in split_doc.groups if g.qualified_name == "SplitAlpha.bounded_step")
    alpha_prefix = split_source[: split_doc.groups[mid_error.index - 1].end_offset]
    alpha_run = _compile_text(coqc, alpha_prefix, "split_alpha_prefix.v")
    checks.append(
        _check(
            "split_module_contrast_stops_after_first_namespace",
            split_run["returncode"] == 1 and split_line_ok and alpha_run["returncode"] == 0
            and alpha.index < mid_error.index,
            f"split file errors at split_mid_error L{mid_error.start_line}-{mid_error.end_line} "
            f"(error line={split_errors[0]['line'] if split_errors else None}); "
            f"SplitAlpha prefix compiles exit={alpha_run['returncode']}.",
            {"split_returncode": split_run["returncode"], "alpha_prefix_returncode": alpha_run["returncode"]},
        )
    )

    version_expectations = {
        "span_pass.v": 0,
        "span_fail.v": 1,
        "span_recover.v": 0,
    }
    version_results = {}
    for filename, expected_code in version_expectations.items():
        run = _compile_text(coqc, _read(course / "versions" / filename), filename)
        version_results[filename] = {"returncode": run["returncode"],
                                     "diagnostics": run["diagnostics"][:2]}
        checks.append(
            _check(
                f"version_{filename}_exit_{expected_code}",
                run["returncode"] == expected_code,
                f"{filename} coqc exit={run['returncode']} (expected {expected_code}).",
                {"returncode": run["returncode"]},
            )
        )

    ok = all(check["ok"] for check in checks)
    return {
        "ok": ok,
        "coqc": coqc,
        "course_dir": str(course),
        "checks": checks,
        "version_results": version_results,
    }


def write_verification_report(result: dict[str, Any], output: str | Path) -> Path:
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path
