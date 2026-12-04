"""Record-view composition example for webargs.

The record archive route ``/record/<ref>`` uses the path ``ref`` to locate
the registered record (``R7``), while the query string carries a draft
number ``ref=D2`` that the user wants to compare against it.  Both sources
are parsed through their own webargs constraints and combined by an explicit
:meth:`webargs.core.Parser.compose` binding plan, so the view receives both
normalized values with independent provenance.

This script is also a self-checking verification of the composition
contract described by the task:

* ``GET /record/R7?ref=D2`` delivers path ``R7`` and query candidate ``D2``
  and records which constraint/version each value passed through.
* A user decorator with declared keyword parameters reads the path identity
  and the request-established candidate and decides whether to continue.
* An unresolved same-target collision with the default (error) policy
  produces a structured receipt naming the interface and every participating
  source/version; the business save never runs and Flask's route kwargs are
  not modified.
* The legacy single-value behavior remains available through an explicit
  ``override`` policy/configuration.
* A ``namespace`` policy / per-source namespaces keep same-named sources
  apart, including when several declarations share one schema.

Run with the workspace interpreter::

    .venv\\Scripts\\python.exe examples\\record_composition_example.py
"""

from __future__ import annotations

import functools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from flask import Flask, request
from marshmallow import Schema, fields

from webargs.core import (
    CONFLICT_NAMESPACE,
    CONFLICT_OVERRIDE,
    BindingConflictReport,
    Source,
    WebargsBindingError,
    get_current_binding_records,
)
from webargs.flaskparser import FlaskParser


class RecordPathSchema(Schema):
    """Constraint for the path-owned business identity."""

    ref = fields.String(required=True)


class DraftQuerySchema(Schema):
    """Constraint for the query-supplied draft comparison candidate."""

    ref = fields.String(required=True)


class SharedRefSchema(Schema):
    """One schema reused by multiple declarations in one request."""

    ref = fields.String()


# Module-level observations that stand in for the application's audit trail,
# gate log, save side effects, and conflict receipts.
AUDIT: list[dict] = []
GATE_LOG: list[dict] = []
SAVED: list[dict] = []
RECEIPTS: list[dict] = []
CONFLICT_VIEW_ARGS: list[dict] = []

COMPARABLE = {("R7", "D2")}


def decide_continuation(record_id: str, candidate: str) -> dict:
    if (record_id, candidate) in COMPARABLE:
        return {"continue": True, "reason": None}
    return {"continue": False, "reason": "candidate is not a comparable draft for this record"}


def candidate_gate(*, identity_param: str = "ref", candidate_param: str = "candidate",
                   gate_version: str = "candidate-gate/1"):
    """A plain Python decorator with declared keyword parameters.

    It reads the path business identity and the request-established candidate
    from the bound kwargs and decides whether the business block may run.
    """

    def decorate(view):
        @functools.wraps(view)
        def gated(*args, **kwargs):
            identity = kwargs.get(identity_param)
            candidate = kwargs.get(candidate_param)
            decision = decide_continuation(identity, candidate)
            GATE_LOG.append(
                {
                    "gate_version": gate_version,
                    "identity": identity,
                    "candidate": candidate,
                    "decision": decision,
                }
            )
            if not decision["continue"]:
                return {
                    "gate": "halt",
                    "ref": identity,
                    "candidate": candidate,
                    "saved": False,
                    "reason": decision["reason"],
                }
            return view(*args, **kwargs)

        return gated

    return decorate


def build_app() -> Flask:
    app = Flask("record-composition")
    parser = FlaskParser()
    legacy_parser = FlaskParser(conflict_policy=CONFLICT_OVERRIDE)

    def record_audit_sink(records) -> None:
        AUDIT.extend(record.to_dict() for record in records)

    def conflict_receipt(report: BindingConflictReport):
        receipt = report.to_dict()
        RECEIPTS.append(receipt)
        CONFLICT_VIEW_ARGS.append(dict(request.view_args))
        return receipt, 409

    @app.get("/record/<ref>")
    @parser.compose(
        Source(
            RecordPathSchema(),
            location="path",
            name="record-path",
            constraint="RecordPathSchema@path",
            version="path-constraint/v1",
        ),
        Source(
            DraftQuerySchema(),
            location="query",
            rename={"ref": "candidate"},
            name="draft-query",
            constraint="DraftQuerySchema@query",
            version="draft-constraint/v1",
        ),
        name="record-view-composition",
        version="record-view/v2",
        on_record=record_audit_sink,
    )
    @candidate_gate()
    def record_view(ref, candidate):
        SAVED.append({"ref": ref, "candidate": candidate})
        current = [record.to_dict() for record in get_current_binding_records() or ()]
        return {
            "ref": ref,
            "candidate": candidate,
            "continued": True,
            "saved": True,
            "view_args": dict(request.view_args),
            "audit": current,
        }

    @app.get("/record-conflict/<ref>")
    @parser.compose(
        Source(
            RecordPathSchema(),
            location="path",
            constraint="RecordPathSchema@path",
            version="path-constraint/v1",
        ),
        Source(
            DraftQuerySchema(),
            location="query",
            constraint="DraftQuerySchema@query",
            version="draft-constraint/v1",
        ),
        name="record-conflict-composition",
        version="record-view/v2",
        on_conflict=conflict_receipt,
    )
    @candidate_gate()
    def record_conflict_view(ref):  # pragma: no cover - must never be called
        SAVED.append({"conflict": ref})
        return {"unexpected": True}

    @app.get("/record-raise/<ref>")
    @parser.compose(
        Source(RecordPathSchema(), location="path", version="path-constraint/v1"),
        Source(DraftQuerySchema(), location="query", version="draft-constraint/v1"),
        name="record-raise-composition",
        version="record-view/v2",
    )
    def record_raise_view(ref):  # pragma: no cover - must never be called
        return {"unexpected": ref}

    @app.get("/record-legacy/<ref>")
    @legacy_parser.compose(
        Source(DraftQuerySchema(), location="query"),
        name="record-legacy-composition",
        version="record-view/v1",
    )
    def record_legacy_view(ref, **_kwargs):
        # Explicit override configuration reproduces the old single-value
        # flat injection: the query field wins over the route parameter.
        return {"result": ref}

    @app.get("/record-namespace/<ref>")
    @parser.compose(
        Source(
            SharedRefSchema(),
            location="path",
            namespace="path_slot",
            constraint="SharedRefSchema@path",
            version="shared-schema/v1",
        ),
        Source(
            SharedRefSchema(),
            location="query",
            namespace="query_slot",
            constraint="SharedRefSchema@query",
            version="shared-schema/v1",
        ),
        name="record-namespace-composition",
        version="record-view/v2",
    )
    def record_namespace_view(ref, path_slot, query_slot):
        return {"ref": ref, "path_slot": path_slot, "query_slot": query_slot}

    @app.get("/record-policy-namespace/<ref>")
    @parser.compose(
        Source(RecordPathSchema(), location="path", name="record_path"),
        Source(DraftQuerySchema(), location="query", name="draft_query"),
        name="record-policy-namespace",
        version="record-view/v2",
        conflict=CONFLICT_NAMESPACE,
    )
    def record_policy_namespace_view(ref, draft_query):
        return {"ref": ref, "draft_query": draft_query}

    return app


def main() -> int:
    app = build_app()
    app.testing = True  # let the typed binding error propagate to the test client
    client = app.test_client()
    summary: dict = {}

    # 1. Headline scenario: /record/R7?ref=D2 -> both normalized values.
    response = client.get("/record/R7?ref=D2")
    assert response.status_code == 200, response.data
    body = response.get_json()
    assert body["ref"] == "R7", body
    assert body["candidate"] == "D2", body
    assert body["continued"] is True and body["saved"] is True, body
    assert body["view_args"] == {"ref": "R7"}, body
    assert len(SAVED) == 1 and SAVED[0] == {"ref": "R7", "candidate": "D2"}, SAVED
    assert len(GATE_LOG) == 1 and GATE_LOG[0]["identity"] == "R7", GATE_LOG
    assert GATE_LOG[0]["candidate"] == "D2" and GATE_LOG[0]["decision"]["continue"] is True
    records = body["audit"]
    assert [r["location"] for r in records] == ["path", "query"], records
    by_location = {r["location"]: r for r in records}
    assert by_location["path"]["value"] == "R7"
    assert by_location["path"]["target"] == "ref"
    assert by_location["path"]["constraint"] == "RecordPathSchema@path"
    assert by_location["path"]["decorator_version"] == "path-constraint/v1"
    assert by_location["query"]["value"] == "D2"
    assert by_location["query"]["target"] == "candidate"
    assert by_location["query"]["constraint"] == "DraftQuerySchema@query"
    assert by_location["query"]["decorator_version"] == "draft-constraint/v1"
    assert all(r["interface"] == "record-view-composition" for r in records)
    assert all(r["interface_version"] == "record-view/v2" for r in records)
    summary["headline"] = {"status": response.status_code, "body": body}

    # 2. The gate uses the request-established candidate to halt a non-comparable
    #    candidate; the save action must not run.
    before_saves = len(SAVED)
    halted = client.get("/record/R7?ref=D9")
    assert halted.status_code == 200, halted.data
    halted_body = halted.get_json()
    assert halted_body["gate"] == "halt" and halted_body["saved"] is False, halted_body
    assert halted_body["ref"] == "R7" and halted_body["candidate"] == "D9"
    assert len(SAVED) == before_saves, SAVED
    assert GATE_LOG[-1]["decision"]["continue"] is False
    summary["gate_halt"] = halted_body

    # 3. Unresolved same-target collision -> receipt, no save, no gate,
    #    framework route kwargs untouched.
    conflict_response = client.get("/record-conflict/R7?ref=D2")
    assert conflict_response.status_code == 409, conflict_response.data
    receipt = conflict_response.get_json()
    assert receipt["interface"] == "record-conflict-composition", receipt
    assert receipt["interface_version"] == "record-view/v2"
    assert receipt["policy"] == "error"
    kinds = {c["kind"] for c in receipt["conflicts"]}
    assert "duplicate_target" in kinds or "route_ownership" in kinds, receipt
    participants = [p for c in receipt["conflicts"] for p in c["participants"]]
    versions = {p["decorator_version"] for p in participants}
    assert "path-constraint/v1" in versions and "draft-constraint/v1" in versions, versions
    locations = {p["location"] for p in participants}
    assert {"path", "query"} <= locations, locations
    constraints = {p["constraint"] for p in participants}
    assert {"RecordPathSchema@path", "DraftQuerySchema@query"} <= constraints
    assert len(RECEIPTS) == 1
    assert json.loads(json.dumps(RECEIPTS[0], ensure_ascii=False, default=str)) == receipt
    assert CONFLICT_VIEW_ARGS == [{"ref": "R7"}], CONFLICT_VIEW_ARGS
    # The conflict is rejected by the binding stage: no business save.
    assert len(SAVED) == before_saves, SAVED
    assert len(GATE_LOG) == 2  # headline + halted; the conflict route gate never ran
    summary["conflict_receipt"] = receipt

    # 4. Without an on_conflict sink the binding stage raises the typed error.
    try:
        client.get("/record-raise/R7?ref=D2")
    except WebargsBindingError as error:
        assert error.report.interface == "record-raise-composition"
        assert error.report.conflicts
        summary["raised_conflict"] = str(error.report).splitlines()[0]
    else:
        raise AssertionError("expected WebargsBindingError from /record-raise")

    # 5. Explicit override configuration keeps the old single-value usage.
    legacy_response = client.get("/record-legacy/R7?ref=D2")
    assert legacy_response.status_code == 200, legacy_response.data
    legacy_body = legacy_response.get_json()
    assert legacy_body == {"result": "D2"}, legacy_body
    summary["legacy_override"] = legacy_body

    # 6. Per-source namespaces keep same-named sources (even one shared schema)
    #    in independent namespaces.
    ns_response = client.get("/record-namespace/R7?ref=D2")
    assert ns_response.status_code == 200, ns_response.data
    ns_body = ns_response.get_json()
    assert ns_body == {
        "ref": "R7",
        "path_slot": {"ref": "R7"},
        "query_slot": {"ref": "D2"},
    }, ns_body
    summary["namespaces"] = ns_body

    # 7. The namespace conflict policy preserves the path identity flat and
    #    moves the colliding query source into its own namespace.
    policy_ns = client.get("/record-policy-namespace/R7?ref=D2")
    assert policy_ns.status_code == 200, policy_ns.data
    policy_ns_body = policy_ns.get_json()
    assert policy_ns_body["ref"] == "R7", policy_ns_body
    assert policy_ns_body["draft_query"] == {"ref": "D2"}, policy_ns_body
    summary["policy_namespace"] = policy_ns_body

    print("RECORD_COMPOSITION_DEMO_OK")
    print(json.dumps(summary, ensure_ascii=False, default=str, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
