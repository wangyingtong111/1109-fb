"""End-to-end demonstration and machine-readable snapshot generator.

Runs the two real sertop profiles over the equality sample, independently
compiles the completed lemmas with sercomp, and writes a JSON report.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from goaldiff import compare_and_compile


ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "samples" / "equality.v"


def main():
    source = SAMPLE.read_text(encoding="utf-8")
    report = compare_and_compile(
        chunks=[source],
        source=source,
        workdir=ROOT / "_work",
        name="equality.v",
        fpath="equality.v",
    )
    print("backend left ok:", report.left.ok, "steps:",
          len(report.left.steps))
    print("backend right ok:", report.right.ok, "steps:",
          len(report.right.steps))
    print("summary:", report.counts())
    print("compile left:", report.compile_left.ok,
          "right:", report.compile_right.ok)
    for d in report.diffs:
        if d.status != "same":
            print(f"  [{d.status}] step {d.sentence_index}: "
                  f"{(d.left_sentence or '').strip()[:32]!r} {d.detail or ''}")
    out = ROOT / "report.json"
    out.write_text(json.dumps(report.to_json(), indent=2, ensure_ascii=False),
                   encoding="utf-8")
    print("wrote", out)


if __name__ == "__main__":
    main()
