"""Compare observation rounds without conflating reused addresses.

A program may stop and resume at the same virtual addresses while backing a
view with freshly copied bytes.  Address numbers alone therefore never identify
an observation: the observation id, mapping fingerprint and content digests
are all considered.
"""

from __future__ import annotations

from typing import Any, Dict, List

from pygdbmi.viewforensics.bundle import EvidenceBundle
from pygdbmi.viewforensics.model import ViewSpec


def _view_index(report: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {entry["name"]: entry for entry in report["views"]}


def compare_observations(
    bundle: EvidenceBundle, first_id: str, second_id: str
) -> Dict[str, Any]:
    """Compare two stored observations and explain address reuse."""

    first_manifest = bundle.load_manifest(first_id)
    second_manifest = bundle.load_manifest(second_id)
    first_report = first_manifest["report"]
    second_report = second_manifest["report"]

    if first_id == second_id:
        relation = "same_observation"
    elif first_report["maps_sha256"] == second_report["maps_sha256"]:
        relation = "distinct_observations_same_mapping_generation"
    else:
        relation = "distinct_observations_new_mapping_generation"

    first_views = _view_index(first_report)
    second_views = _view_index(second_report)
    view_changes: List[Dict[str, Any]] = []
    for name in sorted(set(first_views) | set(second_views)):
        before = first_views.get(name)
        after = second_views.get(name)
        change: Dict[str, Any] = {"name": name}
        if before is None or after is None:
            change["address_reuse"] = False
            change["detail"] = "view missing in one of the observations"
        else:
            same_address = (
                before["start"] == after["start"]
                and before["size"] == after["size"]
            )
            change["address_reuse"] = same_address
            change["before"] = before
            change["after"] = after
            if same_address and relation != "same_observation":
                change["detail"] = (
                    "address numbers were reused but this is new data from a "
                    "distinct observation"
                )
            elif same_address:
                change["detail"] = "identical observation record"
            else:
                change["detail"] = "the view moved to a different range"
        view_changes.append(change)

    return {
        "first_observation_id": first_id,
        "second_observation_id": second_id,
        "relation": relation,
        "first_verdict": first_report["verdict"],
        "second_verdict": second_report["verdict"],
        "mapping_generation_changed": (
            first_report["maps_sha256"] != second_report["maps_sha256"]
        ),
        "view_changes": view_changes,
    }


def parse_view_spec(value: str) -> ViewSpec:
    """Parse a ``name:0xstart:size`` view descriptor."""

    parts = value.split(":")
    if len(parts) != 3:
        raise ValueError(
            "view descriptor must look like view_a:0x7f000000:4096, got %r"
            % value
        )
    name, start_text, size_text = parts
    return ViewSpec(name=name, start=int(start_text, 0), size=int(size_text, 0))
