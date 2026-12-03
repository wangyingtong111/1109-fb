"""Tests for the target-aware link resolution contract.

These tests encode the archive-preview -> "view in the published version"
scenario from the task prompt:

- a same-group preview link inherits ``region`` from the current request;
- a cross-target published link uses the target's own business default;
- explicit caller values always win;
- nested modules that share a field name keep source identity for trace;
- one call can be read back with every selected field and its origin;
- a missing required business field reports the target's real location;
- legacy numeric and new short-code routes form declared fallback candidates
  without consuming the caller's explicit values;
- a preview-only same-named context value never becomes a query string;
- target transforms and several blueprint default hooks are attributed;
- later classic link calls never retain values from a special call.
"""

from __future__ import annotations

import json

import pytest
from werkzeug.routing import BuildError

import flask
from flask import Blueprint
from flask import Flask
from flask import LinkBuildError
from flask import LinkResolution
from flask import LinkCandidate
from flask import LinkField
from flask import LinkPolicy
from flask import resolve_link
from flask import url_for
from flask.globals import _cv_app
from flask.linking import resolve_link as engine_resolve


def _core_app() -> Flask:
    """draft mounted at /draft and live at /live, each with /<region>."""
    app = Flask("links")
    draft = Blueprint("draft", "draft")
    live = Blueprint("live", "live")

    @draft.route("/<region>")
    def draft_view(region: str) -> str:
        return region

    @live.route("/<region>")
    def live_view(region: str) -> str:
        return region

    app.register_blueprint(draft, url_prefix="/draft")
    app.register_blueprint(live, url_prefix="/live")

    app.add_link_policy(
        LinkPolicy(
            target="draft.*",
            fields={"region": LinkField(inherit="same_blueprint")},
            name="draft-inherits-current-group",
        )
    )
    app.add_link_policy(
        LinkPolicy(
            target="live.*",
            fields={"region": LinkField(default="main")},
            name="live-business-default-main",
        )
    )
    return app


def test_critical_flask_06_core_expected_locations() -> None:
    """The archived acceptance case: /draft/test, /live/main, /live/south."""
    app = _core_app()

    with app.test_request_context("/draft/test"):
        same_group = url_for("draft.draft_view")
        live_default = url_for("live.live_view")
        live_explicit = url_for("live.live_view", region="south")

        draft_trace = resolve_link("draft.draft_view")
        live_trace = resolve_link("live.live_view")
        south_trace = resolve_link("live.live_view", region="south")

    assert same_group == "/draft/test"
    assert live_default == "/live/main"
    assert live_explicit == "/live/south"

    assert draft_trace.ok and draft_trace.url == "/draft/test"
    assert draft_trace.fields["region"].origin == "request"
    assert draft_trace.fields["region"].value == "test"
    assert draft_trace.fields["region"].source["blueprint"] == "draft"
    assert draft_trace.fields["region"].source["endpoint"] == "draft.draft_view"
    assert draft_trace.fields["region"].source["rule"] == "/draft/<region>"

    assert live_trace.ok and live_trace.url == "/live/main"
    assert live_trace.fields["region"].origin == "target"
    assert live_trace.fields["region"].value == "main"
    assert live_trace.fields["region"].source == {"kind": "default"}

    assert south_trace.url == "/live/south"
    assert south_trace.fields["region"].origin == "explicit"
    assert south_trace.fields["region"].value == "south"

    # The readback is plain JSON data for the same call.
    explained = json.loads(json.dumps(live_trace.explain(), default=str))
    assert explained["selected_rule"] == "/live/<region>"
    assert explained["fields"]["region"]["origin"] == "target"


def test_critical_case_with_lambda_endpoints_like_author_probe() -> None:
    """Mirror probes/flask-06.py shape but with the target contract instead
    of a global hook that copies request view args into every endpoint."""
    app = Flask("links")
    draft = Blueprint("draft", "draft")
    live = Blueprint("live", "live")
    draft.add_url_rule("/<region>", view_func=lambda region: region)
    live.add_url_rule("/<region>", view_func=lambda region: region)
    app.register_blueprint(draft, url_prefix="/draft")
    app.register_blueprint(live, url_prefix="/live")
    app.add_link_policy(
        LinkPolicy(
            target="draft.*",
            fields={"region": LinkField(inherit="same_blueprint")},
        )
    )
    app.add_link_policy(
        LinkPolicy(target="live.*", fields={"region": LinkField(default="main")})
    )

    with app.test_request_context("/draft/test"):
        assert url_for("draft.<lambda>") == "/draft/test"
        assert url_for("live.<lambda>") == "/live/main"
        assert url_for("live.<lambda>", region="south") == "/live/south"


def test_legacy_same_blueprint_logic_still_works_without_policies() -> None:
    """The old blueprint-scoped url_defaults hooks keep working exactly as
    before: the draft hook inherits the current request region inside its own
    blueprint, and the live hook supplies its business default with
    ``setdefault`` so explicit values still win."""
    app = Flask("legacy")
    draft = Blueprint("draft", "draft")
    live = Blueprint("live", "live")

    @draft.url_defaults
    def inherit_current_region(endpoint: str, values: dict) -> None:
        if flask.request.view_args:
            values.setdefault("region", flask.request.view_args["region"])

    @live.url_defaults
    def live_business_region(endpoint: str, values: dict) -> None:
        values.setdefault("region", "main")

    @draft.route("/<region>")
    def draft_view(region: str) -> str:
        return region

    @live.route("/<region>")
    def live_view(region: str) -> str:
        return region

    app.register_blueprint(draft, url_prefix="/draft")
    app.register_blueprint(live, url_prefix="/live")

    with app.test_request_context("/draft/test"):
        assert url_for("draft.draft_view") == "/draft/test"
        assert url_for("live.live_view") == "/live/main"
        assert url_for("live.live_view", region="south") == "/live/south"


def test_naive_global_request_copy_is_the_leak_shortcut() -> None:
    """Document the shortcut failure from the task calibration: a global
    url_defaults hook copying the current view arg forces ``test`` onto the
    unrelated live target."""
    app = Flask("leak")
    draft = Blueprint("draft", "draft")
    live = Blueprint("live", "live")
    draft.add_url_rule("/<region>", endpoint="view", view_func=lambda region: region)
    live.add_url_rule("/<region>", endpoint="view", view_func=lambda region: region)
    app.register_blueprint(draft, url_prefix="/draft")
    app.register_blueprint(live, url_prefix="/live")

    @app.url_defaults
    def copy_request_region(endpoint: str, values: dict) -> None:
        if flask.request.view_args:
            values.setdefault("region", flask.request.view_args["region"])

    with app.test_request_context("/draft/test"):
        assert url_for("draft.view") == "/draft/test"
        # The wrong cross-version link produced by the shortcut.
        assert url_for("live.view") == "/live/test"


def _nested_app() -> Flask:
    app = Flask("nested")
    archive = Blueprint("archive", "archive")
    preview = Blueprint("preview", "preview")

    @archive.route("/<region>/docs/<doc_id>")
    def docs(region: str, doc_id: str) -> str:
        return f"{region}/{doc_id}"

    @preview.route("/<region>/items/<item_id>")
    def items(region: str, item_id: str) -> str:
        return f"{region}/{item_id}"

    archive.register_blueprint(preview, url_prefix="/preview")
    app.register_blueprint(archive, url_prefix="/archive")

    app.add_link_policy(
        LinkPolicy(
            target="archive.preview.*",
            fields={
                "region": LinkField(inherit="same_blueprint"),
                "item_id": LinkField(inherit="same_blueprint"),
            },
            name="inner-preview-identity",
        )
    )
    app.add_link_policy(
        LinkPolicy(
            target="archive.docs",
            fields={
                "region": LinkField(default="catalog-main"),
                "doc_id": LinkField(default="doc-001"),
            },
            name="outer-archive-business-default",
        )
    )
    return app


def test_nested_same_field_name_keeps_source_identity() -> None:
    app = _nested_app()

    with app.test_request_context("/archive/preview/test/items/7"):
        inner = resolve_link("archive.preview.items")
        outer = resolve_link("archive.docs")

    assert inner.ok
    assert inner.url == "/archive/preview/test/items/7"
    inner_region = inner.fields["region"]
    assert inner_region.origin == "request"
    assert inner_region.value == "test"
    assert inner_region.source["endpoint"] == "archive.preview.items"
    assert inner_region.source["blueprint"] == "archive.preview"
    assert inner_region.source["rule"] == "/archive/preview/<region>/items/<item_id>"

    assert outer.ok
    assert outer.url == "/archive/catalog-main/docs/doc-001"
    assert outer.fields["region"].origin == "target"
    assert outer.fields["region"].value == "catalog-main"
    assert "test" not in outer.url

    readback = json.loads(json.dumps(inner.explain(), default=str))
    assert readback["selected_rule"] == "/archive/preview/<region>/items/<item_id>"
    assert readback["fields"]["region"]["source"]["blueprint"] == "archive.preview"


def test_same_name_across_nested_identities_is_not_borrowed() -> None:
    """From an outer archive request carrying region=catalog-main, generating
    the inner preview link must not reuse that same-named outer value."""
    app = _nested_app()

    with app.test_request_context("/archive/catalog-main/docs/doc-001"):
        assert flask.request.blueprint == "archive"
        inner = resolve_link("archive.preview.items")

    assert inner.ok is False
    assert inner.url is None
    attempt = inner.attempts[0]
    assert attempt.endpoint == "archive.preview.items"
    assert attempt.rule_path == "/archive/preview/<region>/items/<item_id>"
    assert set(attempt.missing) == {"item_id", "region"}
    assert attempt.error_type == "BuildError"

    with pytest.raises(LinkBuildError) as exc_info:
        inner.require_url()
    assert exc_info.value.resolution is inner
    assert "archive.preview.items" in str(exc_info.value)

    # Classic url_for still raises the stock BuildError for the same gap.
    with app.test_request_context("/archive/catalog-main/docs/doc-001"):
        with pytest.raises(BuildError):
            url_for("archive.preview.items")


def test_missing_required_business_field_reports_target_location() -> None:
    app = Flask("missing")
    live = Blueprint("live", "live")

    @live.route("/<region>/reports/<report_id>")
    def report(region: str, report_id: str) -> str:
        return report_id

    app.register_blueprint(live, url_prefix="/live")
    app.add_link_policy(
        LinkPolicy(
            target="live.*",
            fields={
                "region": LinkField(default="main"),
                "report_id": LinkField(),
            },
        )
    )

    with app.test_request_context("/draft/test"):
        resolution = resolve_link("live.report")
        assert resolution.ok is False
        attempt = resolution.attempts[0]
        assert attempt.rule_path == "/live/<region>/reports/<report_id>"
        assert attempt.missing == ["report_id"]
        assert resolution.explain()["candidates"][0]["rule"] == (
            "/live/<region>/reports/<report_id>"
        )
        with pytest.raises(LinkBuildError):
            resolution.require_url()


def _fallback_app() -> tuple[Flask, dict[str, object]]:
    app = Flask("routes")
    live = Blueprint("live", "live")
    legacy_numbers: dict[str, object] = {}

    @live.route("/<region>/numbers/<int:number>")
    def old_number(region: str, number: int) -> str:
        return str(number)

    @live.route("/<region>/s/<code>")
    def short_code(region: str, code: str) -> str:
        return code

    app.register_blueprint(live, url_prefix="/live")
    app.add_link_policy(
        LinkPolicy(
            target="live.formal_address",
            name="formal-address-two-generations",
            fields={"region": LinkField(default="main")},
            candidates=[
                LinkCandidate(
                    endpoint="live.old_number",
                    label="legacy numeric route",
                    fields={
                        "number": LinkField(
                            factory=lambda: legacy_numbers.get("number")
                        )
                    },
                ),
                LinkCandidate(
                    endpoint="live.short_code",
                    label="new external short-code route",
                    fields={"code": LinkField(default="ext-77")},
                ),
            ],
        )
    )
    return app, legacy_numbers


def test_declared_alternative_route_fallback_preserves_explicit_values() -> None:
    app, legacy_numbers = _fallback_app()

    with app.test_request_context("/draft/test"):
        ctx = _cv_app.get()
        adapter = ctx.url_adapter
        payload = {"region": "south"}
        resolution = engine_resolve(
            app, adapter, "live.formal_address", payload, force_external=False
        )
        # The caller's explicit mapping is never consumed/mutated.
        assert payload == {"region": "south"}

    assert resolution.ok
    assert resolution.fallback is True
    assert resolution.selected_index == 1
    assert resolution.endpoint == "live.short_code"
    assert resolution.rule_path == "/live/<region>/s/<code>"
    assert resolution.url == "/live/south/s/ext-77"

    old_attempt, new_attempt = resolution.attempts
    assert old_attempt.endpoint == "live.old_number"
    assert old_attempt.ok is False
    assert old_attempt.error_type == "BuildError"
    assert old_attempt.missing == ["number"]
    assert old_attempt.rule_path == "/live/<region>/numbers/<int:number>"
    assert new_attempt.ok is True
    assert new_attempt.fields["region"].origin == "explicit"
    assert new_attempt.fields["code"].origin == "target"

    readback = json.loads(json.dumps(resolution.explain(), default=str))
    assert readback["fallback"] is True
    assert [c["endpoint"] for c in readback["candidates"]] == [
        "live.old_number",
        "live.short_code",
    ]
    assert [c["ok"] for c in readback["candidates"]] == [False, True]

    # An explicit short code is pinned on the usable route and does not get
    # consumed by the failed legacy attempt.
    with app.test_request_context("/draft/test"):
        pinned = app.resolve_link(
            "live.formal_address", region="south", code="caller-code"
        )
    assert pinned.url == "/live/south/s/caller-code"
    assert pinned.fields["code"].origin == "explicit"
    assert pinned.fallback is True
    assert legacy_numbers == {}


def test_fallback_all_candidates_unavailable_reports_all_locations() -> None:
    app = Flask("all-fail")
    live = Blueprint("live", "live")

    @live.route("/<region>/numbers/<int:number>")
    def old_number(region: str, number: int) -> str:
        return str(number)

    @live.route("/<region>/s/<code>")
    def short_code(region: str, code: str) -> str:
        return code

    app.register_blueprint(live, url_prefix="/live")
    app.add_link_policy(
        LinkPolicy(
            target="live.formal_address",
            candidates=[
                LinkCandidate(
                    endpoint="live.old_number",
                    fields={"number": LinkField(factory=lambda: None)},
                ),
                LinkCandidate(
                    endpoint="live.short_code",
                    fields={"code": LinkField(factory=lambda: None)},
                ),
            ],
        )
    )

    with app.test_request_context("/"):
        resolution = app.resolve_link("live.formal_address")
    assert resolution.ok is False
    assert len(resolution.attempts) == 2
    assert all(attempt.ok is False for attempt in resolution.attempts)
    assert {attempt.rule_path for attempt in resolution.attempts} == {
        "/live/<region>/numbers/<int:number>",
        "/live/<region>/s/<code>",
    }
    with pytest.raises(LinkBuildError):
        resolution.require_url()
    json.dumps(resolution.explain(), default=str)


def test_preview_only_same_named_value_never_enters_query_string() -> None:
    app = Flask("preview-vs-live")
    preview = Blueprint("preview", "preview")
    live = Blueprint("live", "live")

    @preview.route("/<region>/item/<item_id>")
    def preview_item(region: str, item_id: str) -> str:
        return item_id

    @live.route("/<region>")
    def live_view(region: str) -> str:
        return region

    app.register_blueprint(preview, url_prefix="/preview")
    app.register_blueprint(live, url_prefix="/live")
    app.add_link_policy(
        LinkPolicy(target="live.*", fields={"region": LinkField(default="main")})
    )

    with app.test_request_context("/preview/local-test/item/9?region=query-only"):
        assert flask.request.view_args["region"] == "local-test"
        assert flask.request.args["region"] == "query-only"
        resolution = resolve_link("live.live_view")
        classic = url_for("live.live_view")

    assert resolution.url == "/live/main"
    assert "?" not in resolution.url
    assert classic == "/live/main"
    assert "local-test" not in resolution.url
    assert "query-only" not in resolution.url
    assert set(resolution.fields) == {"region"}
    assert resolution.fields["region"].origin == "target"


def test_successive_calls_do_not_retain_special_values() -> None:
    app = _core_app()

    with app.test_request_context("/draft/test"):
        assert url_for("live.live_view", region="south") == "/live/south"
        assert url_for("live.live_view") == "/live/main"
        assert resolve_link("live.live_view", region="south").url == "/live/south"
        assert resolve_link("live.live_view").url == "/live/main"
        assert url_for("draft.draft_view") == "/draft/test"

    # A different source request changes only inherited fields; target
    # defaults remain stable and no value is cached between contexts.
    with app.test_request_context("/draft/dev"):
        assert url_for("draft.draft_view") == "/draft/dev"
        assert url_for("live.live_view") == "/live/main"

    with app.test_request_context("/draft/test"):
        assert url_for("draft.draft_view") == "/draft/test"
        assert url_for("live.live_view") == "/live/main"


def test_transform_and_multiple_blueprint_hooks_are_attributed() -> None:
    app = Flask("hooks")
    catalog = Blueprint("catalog", "catalog")
    hook_calls: list[str] = []

    @catalog.url_defaults
    def catalog_code_default(endpoint: str, values: dict) -> None:
        hook_calls.append("catalog_code_default:" + endpoint)
        values.setdefault("code", "blueprint-code")

    @catalog.url_defaults
    def catalog_observer(endpoint: str, values: dict) -> None:
        hook_calls.append("catalog_observer:" + endpoint)

    @catalog.route("/<region>/<code>")
    def entry(region: str, code: str) -> str:
        return f"{region}/{code}"

    app.register_blueprint(catalog, url_prefix="/catalog")
    app.add_link_policy(
        LinkPolicy(
            target="catalog.*",
            fields={
                "region": LinkField(inherit=True, transform=str.upper),
            },
        )
    )

    with app.test_request_context("/catalog/test/req-code"):
        resolution = resolve_link("catalog.entry")
        classic = url_for("catalog.entry")

    assert resolution.ok
    assert resolution.url == "/catalog/TEST/blueprint-code"
    assert classic == "/catalog/TEST/blueprint-code"

    region_selection = resolution.fields["region"]
    assert region_selection.origin == "request"
    assert region_selection.value == "TEST"
    assert region_selection.raw_value == "test"
    assert region_selection.transformed is True

    code_selection = resolution.fields["code"]
    assert code_selection.origin == "hook"
    assert code_selection.value == "blueprint-code"
    assert code_selection.source["hook"] == "catalog_code_default"
    assert code_selection.source["scope"] == "catalog"

    # Both hooks run for each of the two generation calls (resolve_link and
    # the policy-aware url_for), exactly once per call.
    assert hook_calls.count("catalog_code_default:catalog.entry") == 2
    assert hook_calls.count("catalog_observer:catalog.entry") == 2
    json.dumps(resolution.explain(), default=str)


def test_module_level_resolve_link_uses_current_app() -> None:
    app = _core_app()

    with app.test_request_context("/draft/test"):
        resolution = flask.resolve_link("live.live_view")

    assert isinstance(resolution, LinkResolution)
    assert resolution.url == "/live/main"
    assert flask.LinkPolicy is LinkPolicy
    assert flask.LinkField is LinkField
    assert flask.LinkCandidate is LinkCandidate
    assert flask.LinkBuildError is LinkBuildError


if __name__ == "__main__":  # pragma: no cover
    import sys

    raise SystemExit(
        pytest.main(
            [__file__, "-v", "-p", "no:cacheprovider", *sys.argv[1:]]
        )
    )
