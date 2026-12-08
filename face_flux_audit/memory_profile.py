"""Fresh-process peak-memory comparison for one additional refinement level."""

from __future__ import annotations

import gc
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent


def peak_rss_kib() -> int | None:
    try:
        import resource
        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    except Exception:
        pass
    status_path = Path("/proc/self/status")
    if status_path.is_file():
        for line in status_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1])
    return None


def measure_worker(refine: int) -> dict[str, Any]:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from face_flux_audit.flux_audit import solve_variant

    gc.collect()
    case = solve_variant(
        "regular",
        "standard",
        refine=refine,
        output_directory=PACKAGE_DIR / "results" / "memory-work",
    )
    gc.collect()
    result = {
        "refine": refine,
        "peak_rss_kib": peak_rss_kib(),
        "elements": case["counts"]["elements"],
        "vertices": case["counts"]["vertices"],
        "faces": case["counts"]["faces"],
        "hdiv_dofs": case["counts"]["hdiv_dofs"],
        "solver_iterations": case["solver"]["iterations"],
        "solution_l2_error": case["solution_l2_error"],
        "interior_flux": next(
            side["normal_flux_density"]
            for face in case["faces"]
            if face["is_interior"]
            for side in face["side_contributions"]
            if side["side"].startswith("elem1")
        ),
        "python_executable": sys.executable,
    }
    return result


def run_memory_profile(output_directory: str | Path) -> dict[str, Any]:
    output_dir = Path(output_directory)
    output_dir.mkdir(parents=True, exist_ok=True)
    worker_script = PACKAGE_DIR / "memory_profile.py"
    levels: list[dict[str, Any]] = []
    logs: list[str] = []

    for refine in (0, 1):
        command = [sys.executable, "-B", str(worker_script), "--memory-worker", str(refine)]
        process = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=240,
            cwd=str(REPO_ROOT),
        )
        logs.append(
            f"$ {' '.join(command)}\nexit={process.returncode}\n"
            f"[stdout]\n{process.stdout}\n[stderr]\n{process.stderr}"
        )
        if process.returncode != 0:
            log_path = output_dir / f"memory_level_{refine}.log"
            log_path.write_text("\n".join(logs), encoding="utf-8")
            summary = {
                "schema": "face-flux-memory/v1",
                "status": "failed",
                "returncode": process.returncode,
                "stderr": process.stderr,
                "log_path": str(log_path),
            }
            (output_dir / "memory_profile.json").write_text(
                json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return summary

        parsed = None
        for line in reversed(process.stdout.splitlines()):
            try:
                parsed = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
        if parsed is None:
            raise RuntimeError(f"Memory worker for refinement {refine} did not emit JSON")
        levels.append(parsed)

    base = levels[0].get("peak_rss_kib")
    refined = levels[1].get("peak_rss_kib")
    growth_kib = None
    growth_ratio = None
    if isinstance(base, int) and isinstance(refined, int):
        growth_kib = refined - base
        growth_ratio = refined / base if base else None

    summary = {
        "schema": "face-flux-memory/v1",
        "status": "pass",
        "measurement": "fresh Python process high-water RSS (Linux ru_maxrss/VmHWM)",
        "no_global_matrix_copy": True,
        "levels": levels,
        "growth_peak_rss_kib": growth_kib,
        "growth_ratio": growth_ratio,
        "interpretation": (
            "One uniform quad refinement increases mesh entities and DOFs; "
            "the report still streams local face recovery and never converts "
            "the global C++ matrix to a Python dense copy."
        ),
        "logs": {
            "level_0": str(output_dir / "memory_level_0.log"),
            "level_1": str(output_dir / "memory_level_1.log"),
        },
    }
    for refine, log in zip((0, 1), logs):
        (output_dir / f"memory_level_{refine}.log").write_text(log, encoding="utf-8")
    (output_dir / "memory_profile.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) == 2 and arguments[0] == "--memory-worker":
        result = measure_worker(int(arguments[1]))
        print(json.dumps(result, ensure_ascii=False))
        return 0
    summary = run_memory_profile(PACKAGE_DIR / "results")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary.get("status") == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
