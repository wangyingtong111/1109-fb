"""Tests for composed multi-source injection plans.

These cover the record-view contract: a path ``ref`` identifies the registered
record (``R7``) while a query ``ref`` is the draft candidate (``D2``), each
normalized through its own constraint, with provenance, conflict receipts,
namespaces, explicit legacy override, and sync/async parity.
"""

from __future__ import annotations

import functools
import json

import pytest
from flask import Flask, request
from marshmallow import Schema, fields

from webargs import (
    CONFLICT_ERROR,
    CONFLICT_NAMESPACE,
    CONFLICT_OVERRIDE,
    Source,
    WebargsBindingError,
)
from webargs.core import BindingPlan
from webargs.flaskparser import FlaskParser


class RecordPathSchema(Schema):
    ref = fields.String(required=True)


class DraftQuerySchema(Schema):
    ref = fields.String(required=True)


class SharedRefSchema(Schema):
    ref = fields.String()


def make_app(parser: FlaskParser | None = None) -> tuple[Flask, FlaskParser]:
    app = Flask("composition-tests")
    app.config["TESTING"] = True
    return app, parser or FlaskParser()


def candidate_gate(*, candidate_param: str = "candidate", gate_log: list | None = None):
    """A user decorator with declared keyword parameters.

    Reads the path identity and the request-established candidate from the
    bound kwargs and records its decision.
    """

    def decorate(view):
        @functools.wraps(view)
        def gated(*args, **kwargs):
            if gate_log is not None:
                gate_log.append(
                    {
                        "ref": kwargs.get("ref"),
                        "candidate": kwargs.get(candidate_param),
                    }
                )
            return view(*args, **kwargs)

        return gated

    return decorate


def test_critical_webargs_01_both_sources_deliver_r7_and_d2_with_provenance():
    app, parser = make_app()
    audit: list = []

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
        name="record-view",
        version="record-view/v2",
        on_record=audit.extend,
    )
    def record_view(ref, candidate):
        return {
            "ref": ref,
            "candidate": candidate,
            "view_args": dict(request.view_args),
        }

    response = app.test_client().get("/record/R7?ref=D2")
    assert response.status_code == 200, response.data
    body = response.get_json()
    assert body == {"ref": "R7", "candidate": "D2", "view_args": {"ref": "R7"}}

    records = audit
    by_location = {record.location: record for record in records}
    assert set(by_location) == {"path", "query"}
    assert by_location["path"].value == "R7"
    assert by_location["path"].target == "ref"
    assert by_location["path"].constraint == "RecordPathSchema@path"
    assert by_location["path"].decorator_version == "path-constraint/v1"
    assert by_location["query"].value == "D2"
    assert by_location["query"].target == "candidate"
    assert by_location["query"].constraint == "DraftQuerySchema@query"
    assert by_location["query"].decorator_version == "draft-constraint/v1"
    assert all(record.interface == "record-view" for record in records)
    assert all(record.interface_version == "record-view/v2" for record in records)


def test_canonical_probe_shapes_main_and_edge_are_served_by_composition():
    """Mirror probes/webargs-01.py ``run(False)`` and ``run(True)``."""
    app, parser = make_app()

    @app.get("/x/<ref>")
    @parser.compose(
        Source({"ref": fields.String()}, location="path"),
        Source({"candidate": fields.String()}, location="query"),
        name="main-composition",
    )
    def main_view(ref, candidate):
        return {"ref": ref, "candidate": candidate}

    @app.get("/y/<ref>")
    @parser.compose(
        Source({"ref": fields.String()}, location="path"),
        Source({"ref": fields.String()}, location="query", rename={"ref": "candidate"}),
        name="edge-composition",
    )
    def edge_view(ref, candidate):
        return {"ref": ref, "candidate": candidate}

    main_response = app.test_client().get("/x/R7?candidate=D2")
    assert main_response.get_json() == {"ref": "R7", "candidate": "D2"}

    edge_response = app.test_client().get("/y/R7?ref=D2")
    assert edge_response.get_json() == {"ref": "R7", "candidate": "D2"}


def test_conflict_receipt_names_interface_sources_versions_and_skips_business():
    app, parser = make_app()
    receipts: list[dict] = []
    gate_log: list[dict] = []
    saves: list[dict] = []
    view_args_seen: list[dict] = []

    def on_conflict(report):
        receipts.append(report.to_dict())
        view_args_seen.append(dict(request.view_args))
        return report.to_dict(), 409

    @app.get("/record-conflict/<ref>")
    @parser.compose(
        Source(RecordPathSchema(), location="path", version="path-constraint/v1"),
        Source(DraftQuerySchema(), location="query", version="draft-constraint/v1"),
        name="record-conflict",
        version="record-view/v2",
        on_conflict=on_conflict,
    )
    @candidate_gate(gate_log=gate_log)
    def conflict_view(ref):
        saves.append(ref)
        return {"unexpected": True}

    response = app.test_client().get("/record-conflict/R7?ref=D2")
    assert response.status_code == 409
    receipt = response.get_json()
    assert receipt["stage"] == "binding"
    assert receipt["interface"] == "record-conflict"
    assert receipt["interface_version"] == "record-view/v2"
    assert receipt["policy"] == CONFLICT_ERROR
    assert receipt["target_callable"] == "conflict_view"
    assert receipt["parameters"] == ["ref"]
    kinds = {conflict["kind"] for conflict in receipt["conflicts"]}
    assert kinds == {"duplicate_target"}
    participants = [
        participant
        for conflict in receipt["conflicts"]
        for participant in conflict["participants"]
    ]
    assert {p["location"] for p in participants} == {"path", "query"}
    assert {p["decorator_version"] for p in participants} == {
        "path-constraint/v1",
        "draft-constraint/v1",
    }
    assert {p["constraint"] for p in participants} == {
        "RecordPathSchema",
        "DraftQuerySchema",
    }
    assert json.loads(json.dumps(receipts[0], default=str)) == receipt
    # The binding stage rejects before the user gate or business block run.
    assert gate_log == []
    assert saves == []
    # Flask's original route kwargs were not modified.
    assert view_args_seen == [{"ref": "R7"}]


def test_conflict_without_sink_raises_typed_error_with_report():
    app, parser = make_app()

    @app.get("/record-raise/<ref>")
    @parser.compose(
        Source(RecordPathSchema(), location="path"),
        Source(DraftQuerySchema(), location="query"),
        name="record-raise",
    )
    def raise_view(ref):
        return {"ref": ref}

    with pytest.raises(WebargsBindingError) as exc_info:
        app.test_client().get("/record-raise/R7?ref=D2")
    report = exc_info.value.report
    assert report.interface == "record-raise"
    assert report.conflicts
    assert any(c.kind == "duplicate_target" for c in report.conflicts)
    assert "record-raise" in str(exc_info.value)


def test_route_owned_key_collision_is_reported_for_query_source():
    """The exact canonical collision: a query field named like the route param."""
    app, parser = make_app()

    @app.get("/x/<ref>")
    @parser.compose(
        Source({"ref": fields.String()}, location="query"),
        name="single-query",
    )
    def view(ref, **kwargs):
        return {"result": ref}

    with pytest.raises(WebargsBindingError) as exc_info:
        app.test_client().get("/x/R7?ref=D2")
    report = exc_info.value.report
    assert any(conflict.kind == "route_ownership" for conflict in report.conflicts)
    participants = [
        participant
        for conflict in report.conflicts
        for participant in conflict.participants
    ]
    assert participants[0]["source"] == "framework route kwargs"
    assert participants[1]["location"] == "query"
    assert participants[1]["target"] == "ref"


def test_override_policy_keeps_legacy_single_value_last_wins():
    app, parser = make_app()

    @app.get("/override/<ref>")
    @parser.compose(
        Source(RecordPathSchema(), location="path"),
        Source(DraftQuerySchema(), location="query"),
        name="override-composition",
        conflict=CONFLICT_OVERRIDE,
    )
    def override_view(ref, **kwargs):
        return {"result": ref}

    response = app.test_client().get("/override/R7?ref=D2")
    assert response.status_code == 200, response.data
    assert response.get_json() == {"result": "D2"}


def test_parser_conflict_policy_config_selects_override_by_default():
    app = Flask("policy-config")
    app.config["TESTING"] = True
    parser = FlaskParser(conflict_policy=CONFLICT_OVERRIDE)

    @app.get("/legacy-config/<ref>")
    @parser.compose(
        Source(DraftQuerySchema(), location="query"),
        name="legacy-config",
    )
    def legacy_view(ref, **kwargs):
        return {"result": ref}

    response = app.test_client().get("/legacy-config/R7?ref=D2")
    assert response.get_json() == {"result": "D2"}


def test_namespace_sources_keep_same_schema_in_independent_namespaces():
    app, parser = make_app()
    shared_schema = SharedRefSchema()

    @app.get("/ns/<ref>")
    @parser.compose(
        Source(
            shared_schema,
            location="path",
            namespace="path_slot",
            version="shared/v1",
        ),
        Source(
            shared_schema,
            location="query",
            namespace="query_slot",
            version="shared/v1",
        ),
        name="ns-composition",
    )
    def ns_view(ref, path_slot, query_slot):
        return {"ref": ref, "path_slot": path_slot, "query_slot": query_slot}

    response = app.test_client().get("/ns/R7?ref=D2")
    assert response.status_code == 200, response.data
    assert response.get_json() == {
        "ref": "R7",
        "path_slot": {"ref": "R7"},
        "query_slot": {"ref": "D2"},
    }


def test_namespace_policy_moves_colliding_source_into_its_namespace():
    app, parser = make_app()

    @app.get("/policy-ns/<ref>")
    @parser.compose(
        Source(RecordPathSchema(), location="path", name="record_path"),
        Source(DraftQuerySchema(), location="query", name="draft_query"),
        name="policy-ns",
        conflict=CONFLICT_NAMESPACE,
    )
    def policy_ns_view(ref, draft_query):
        return {"ref": ref, "draft_query": draft_query}

    response = app.test_client().get("/policy-ns/R7?ref=D2")
    assert response.status_code == 200, response.data
    assert response.get_json() == {"ref": "R7", "draft_query": {"ref": "D2"}}


def test_compose_supports_async_view_with_same_binding_order():
    app, parser = make_app()

    @app.get("/async-record/<ref>")
    @parser.compose(
        Source(RecordPathSchema(), location="path"),
        Source(DraftQuerySchema(), location="query", rename={"ref": "candidate"}),
        name="async-record",
    )
    async def async_record_view(ref, candidate):
        return {"ref": ref, "candidate": candidate}

    response = app.test_client().get("/async-record/R7?ref=D2")
    assert response.status_code == 200, response.data
    assert response.get_json() == {"ref": "R7", "candidate": "D2"}


def test_compose_forwards_positional_args_in_original_order():
    app, parser = make_app()
    seen: dict = {}

    @parser.compose(
        Source({"ref": fields.String()}, location="query", rename={"ref": "candidate"})
    )
    def view(first, second, ref, candidate):
        seen["positionals"] = (first, second)
        seen["keywords"] = {"ref": ref, "candidate": candidate}
        return "ok"

    with app.test_request_context("/x?ref=D2"):
        result = view("a", "b", ref="R7")

    assert result == "ok"
    assert seen == {
        "positionals": ("a", "b"),
        "keywords": {"ref": "R7", "candidate": "D2"},
    }


def test_binding_plan_copies_kwargs_and_never_mutates_framework_mapping():
    plan = BindingPlan(
        interface="unit-plan",
        interface_version="test/v1",
        sources=[
            Source({"ref": fields.String()}, location="path"),
            Source(
                {"ref": fields.String()},
                location="query",
                rename={"ref": "candidate"},
            ),
        ],
        policy=CONFLICT_ERROR,
    )

    def target(ref, candidate):  # pragma: no cover
        return ref, candidate

    plan.attach_target(target)
    original_kwargs = {"ref": "R7"}
    outcome = plan.bind(original_kwargs, [{"ref": "R7"}, {"ref": "D2"}])

    assert outcome.conflicts == []
    assert outcome.bound_kwargs == {"ref": "R7", "candidate": "D2"}
    assert original_kwargs == {"ref": "R7"}
    assert "candidate" not in original_kwargs
    assert outcome.bound_kwargs is not original_kwargs
    assert [record.target for record in outcome.records] == ["ref", "candidate"]


def test_signature_check_reports_unknown_target_parameter():
    plan = BindingPlan(
        interface="bad-plan",
        interface_version="test/v1",
        sources=[
            Source(
                {"ref": fields.String()},
                location="query",
                rename={"ref": "missing_param"},
            )
        ],
        policy=CONFLICT_ERROR,
    )

    def target(ref):  # no **kwargs
        return ref

    plan.attach_target(target)
    outcome = plan.bind({"ref": "R7"}, [{"ref": "D2"}])
    assert len(outcome.conflicts) == 1
    conflict = outcome.conflicts[0]
    assert conflict.kind == "unbound_parameter"
    assert conflict.target == "missing_param"
    report = plan.build_report(outcome.records, outcome.conflicts)
    assert report.parameters == ["ref"]
    assert "missing_param" in str(report)


def test_invalid_policy_and_empty_sources_are_rejected_at_declaration():
    parser = FlaskParser()
    with pytest.raises(ValueError, match="Invalid conflict policy"):
        parser.compose(Source({"a": fields.Int()}, location="query"), conflict="nope")
    with pytest.raises(ValueError, match="at least one Source"):
        parser.compose()
    with pytest.raises(TypeError, match="Source instances"):
        parser.compose({"a": fields.Int()})  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Invalid conflict_policy"):
        FlaskParser(conflict_policy="nope")


def test_legacy_use_kwargs_keeps_direct_flat_injection():
    """The compatible single-source decorator is unchanged: distinct names
    inject directly; a same-named query field still follows flat update
    order (the old one-value behavior)."""
    app = Flask("legacy")
    app.config["TESTING"] = True
    parser = FlaskParser()

    @app.get("/distinct/<ref>")
    @parser.use_kwargs({"candidate": fields.String()}, location="query")
    def distinct_view(ref, candidate):
        return {"ref": ref, "candidate": candidate}

    @app.get("/same/<ref>")
    @parser.use_kwargs({"ref": fields.String()}, location="query")
    def same_view(ref, **kwargs):
        return {"result": ref}

    client = app.test_client()
    assert client.get("/distinct/R7?candidate=D2").get_json() == {
        "ref": "R7",
        "candidate": "D2",
    }
    assert client.get("/same/R7?ref=D2").get_json() == {"result": "D2"}


def test_flask_view_args_loader_returns_defensive_copy():
    app = Flask("view-args-copy")
    parser = FlaskParser()

    with app.test_request_context("/record/R7"):
        request.view_args = {"ref": "R7"}
        loaded = parser.load_view_args(request, RecordPathSchema())
        assert loaded == {"ref": "R7"}
        loaded["ref"] = "MUTATED"
        assert request.view_args == {"ref": "R7"}


def test_gate_decorator_controls_continuation_using_candidate():
    app, parser = make_app()
    gate_log: list[dict] = []
    saved: list[dict] = []

    def gate(*, candidate_param: str = "candidate"):
        def decorate(view):
            @functools.wraps(view)
            def wrapped(*args, **kwargs):
                gate_log.append(
                    {"ref": kwargs["ref"], "candidate": kwargs[candidate_param]}
                )
                if (kwargs["ref"], kwargs[candidate_param]) != ("R7", "D2"):
                    return {"gate": "halt", "saved": False}
                return view(*args, **kwargs)

            return wrapped

        return decorate

    @app.get("/record/<ref>")
    @parser.compose(
        Source(RecordPathSchema(), location="path"),
        Source(DraftQuerySchema(), location="query", rename={"ref": "candidate"}),
        name="gated-record",
    )
    @gate()
    def gated_record(ref, candidate):
        saved.append({"ref": ref, "candidate": candidate})
        return {"ref": ref, "candidate": candidate, "saved": True}

    client = app.test_client()
    ok = client.get("/record/R7?ref=D2")
    assert ok.get_json() == {"ref": "R7", "candidate": "D2", "saved": True}
    halted = client.get("/record/R7?ref=D9")
    assert halted.get_json() == {"gate": "halt", "saved": False}
    assert saved == [{"ref": "R7", "candidate": "D2"}]
    assert gate_log == [
        {"ref": "R7", "candidate": "D2"},
        {"ref": "R7", "candidate": "D9"},
    ]
