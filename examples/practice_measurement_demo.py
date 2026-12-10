"""Demonstrate the versioned signed-range practice measurement kernel."""

from __future__ import annotations

import json

from leanclient import MeasurementKernel


DOCUMENT = {
    "document_id": "practice-demo",
    "groups": [
        {
            "group_id": "zigzag",
            "segments": [
                {
                    "segment_id": "forward",
                    "start": 0,
                    "end": 5,
                    "range": {
                        "range_id": "range-forward",
                        "lower": 0,
                        "upper": 5,
                    },
                },
                {
                    "segment_id": "backward",
                    "start": 5,
                    "end": 2,
                    "range": {
                        "range_id": "range-backward",
                        "lower": -3,
                        "upper": 0,
                    },
                },
            ],
        },
        {
            "group_id": "incomplete-example",
            "segments": [
                {
                    "segment_id": "established",
                    "delta": 1,
                    "range": {"range_id": "range-established", "lower": 0, "upper": 1},
                },
                {"segment_id": "missing-range"},
            ],
        },
    ],
}


def main() -> None:
    kernel = MeasurementKernel()
    evaluation = kernel.evaluate_document(DOCUMENT)

    print("document:", evaluation["status"], evaluation["document_revision"])
    for group in evaluation["groups"]:
        print(
            "group:",
            group["group_id"],
            group["status"],
            "net=",
            group["net_offset"],
            "blocked=",
            group["blocking_segment_ids"],
        )
        for segment in group["segments"]:
            print(
                "  segment:",
                segment["segment_id"],
                segment["sign"],
                segment["status"],
                "upper=",
                segment["upper_bound"],
                "certificate=",
                segment["certificate_id"],
            )

    forward_certificate = evaluation["groups"][0]["segments"][0]["certificate_id"]
    declaration = kernel.evaluate_declaration(
        {
            "declaration_id": "demo-bound-claim",
            "certificate_id": forward_certificate,
            "value": 5,
            "operator": "==",
        }
    )
    print("declaration:", declaration["status"], declaration["comparison"])

    queries = []
    for index in range(200):
        kind = index % 4
        if kind == 0:
            segment = {
                "segment_id": f"equal-{index}",
                "delta": index + 1,
                "range": {"lower": 0, "upper": index + 1},
            }
        elif kind == 1:
            segment = {
                "segment_id": f"strict-{index}",
                "delta": index + 1,
                "range": {"lower": 0, "upper": index + 2},
            }
        elif kind == 2:
            segment = {
                "segment_id": f"zero-{index}",
                "delta": 0,
                "range": {"lower": -(index + 1), "upper": index + 1},
            }
        else:
            segment = {"segment_id": f"invalid-{index}", "delta": index}
        queries.append({"query_id": f"q-{index:03d}", "type": "segment", "segment": segment})

    batch = kernel.run_batch(queries)
    print(
        json.dumps(
            {
                "query_count": batch["query_count"],
                "elapsed_seconds": round(batch["elapsed_seconds"], 6),
                "evidence_bytes": batch["evidence_bytes"],
                "within_time_limit": batch["within_time_limit"],
                "within_evidence_limit": batch["within_evidence_limit"],
                "kernel_state": batch["kernel_state"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
