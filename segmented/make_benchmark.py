"""Generate 200 short local segment inputs covering every verdict shape."""

from __future__ import annotations

import json
from pathlib import Path


def generate(count: int = 200) -> dict:
    segments = []
    for i in range(1, count + 1):
        mode = i % 8
        if mode == 0:
            # Empty segment: no inputs at all.
            active, inputs, label = True, [], "empty"
        elif mode == 1:
            # Internally cancelling, varying length.
            active = True
            k = (i % 4) + 1
            inputs = [k, -k] + ([0] * (i % 3))
            label = "internal-cancel"
        elif mode == 2:
            # Small nonzero residual.
            active, inputs, label = True, [i % 7, -1, -2], "residual"
        elif mode == 3:
            # Duplicated corrections.
            active = True
            x = (i % 5) + 1
            inputs = [x, x, -2 * x]
            label = "duplicates"
        elif mode == 4:
            # Inactive segment: vacuous regardless of its (nonzero) inputs.
            active, inputs, label = False, [i % 11, i % 5], "inactive"
        elif mode == 5:
            # Mutual-cancel pair member (positive side).
            active, inputs, label = True, [i % 9 + 1, 2], "mutual-pos"
        elif mode == 6:
            # Mutual-cancel pair member (negative side).
            active, inputs, label = True, [-((i % 9) + 3)], "mutual-neg"
        else:
            # Explicit failing segment with concrete residual.
            active, inputs, label = True, [3, 3, i % 4], "failing"
        segments.append({
            "name": i,
            "label": f"{label}-{i}",
            "active": active,
            "condition": (
                "upstream gate open; segment must self-balance"
                if active else
                "upstream gate closed; inactive segment is vacuous"),
            "inputs": inputs,
        })
    return {
        "lesson_id": "benchmark-200",
        "description": "200 short local segments for timing/size budgeting.",
        "segments": segments,
    }


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "segments.bench200.json"
    out.write_text(json.dumps(generate(), indent=2), encoding="utf-8")
    print(f"wrote {out}")
