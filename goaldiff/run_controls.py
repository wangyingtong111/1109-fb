"""Control experiments: a real hypothesis-type change vs a display-only rename.

Both controls start from goals that share the same hypothesis *names*; the
first flips the equation (a genuine obligation change), the second only picks
different display names (which alpha-normalization must erase).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from goaldiff.backends.sercomp_backend import verify_file
from goaldiff.backends.sertop_backend import extract
from goaldiff.core.obligations import diff_results

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT / "samples"


def first_goal_fingerprint(vfile: str):
    result = extract([(SAMPLES / vfile).read_text(encoding="utf-8")],
                     fpath=vfile)
    assert result.ok, result.error
    for step in result.steps:
        if step.obligations:
            return step.obligations[0].fingerprint, step
    raise AssertionError("no goal found in " + vfile)


def main():
    # Independent sercomp compilation of each completed lemma.
    for vfile in ("hyp_version_a.v", "hyp_version_b.v", "hyp_renamed.v"):
        compiled = verify_file(SAMPLES / vfile)
        print(f"sercomp {vfile}: ok={compiled.ok} "
              f"rc={compiled.returncode}")

    fp_a, step_a = first_goal_fingerprint("hyp_version_a.v")
    fp_b, _ = first_goal_fingerprint("hyp_version_b.v")
    fp_r, _ = first_goal_fingerprint("hyp_renamed.v")

    print("\n-- same name H, type changed (n = m) vs (m = n) --")
    print("fingerprints equal:", fp_a == fp_b)

    print("\n-- display rename only (n,m,H) -> (a,b,Hab) --")
    print("fingerprints equal:", fp_a == fp_r)

    # Show the engine's status labels on a paired diff.
    from goaldiff.backends.sertop_backend import WIDE
    left = extract([(SAMPLES / "hyp_version_a.v").read_text(encoding="utf-8")],
                   profile=WIDE, fpath="a.v")
    right_changed = extract(
        [(SAMPLES / "hyp_version_b.v").read_text(encoding="utf-8")],
        profile=WIDE, fpath="b.v")
    right_renamed = extract(
        [(SAMPLES / "hyp_renamed.v").read_text(encoding="utf-8")],
        profile=WIDE, fpath="r.v")
    for label, right in (("type-change", right_changed),
                         ("rename", right_renamed)):
        diffs = diff_results(left, right)
        statuses = sorted({d.status for d in diffs})
        details = [d.detail for d in diffs if d.status == "changed"]
        print(f"{label}: statuses={statuses} details={details}")


if __name__ == "__main__":
    main()
