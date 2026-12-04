import json
from unittest import mock

from flask import Flask
from marshmallow import Schema, fields
from werkzeug.exceptions import HTTPException

from webargs import core
from webargs.core import (
    SOURCE_EMPTY,
    SOURCE_FALLBACK,
    SOURCE_FORM,
    SOURCE_JSON,
)
from webargs.flaskparser import FlaskParser

LOCATION = "json_or_form_with_fallback"


class HelloSchema(Schema):
    name = fields.Str(load_default="World")


class SuggestionParser(FlaskParser):
    def __init__(self, suggestion=core.missing, **kwargs):
        super().__init__(**kwargs)
        self.suggestion = suggestion

    def load_fallback(self, req, schema):
        return self.suggestion


def build_app(parser):
    app = Flask(__name__)
    app.config["TESTING"] = True

    @app.route("/pre", methods=["POST"])
    def pre():
        data = parser.parse(HelloSchema(), location=LOCATION)
        return {"data": data, "source": parser.parsed_source}

    @app.errorhandler(HTTPException)
    def handle_http(err):
        return err.data.get("messages", {"error": err.description}), err.code

    return app


def post(app, body=None, content_type=None):
    client = app.test_client()
    kwargs = {}
    if content_type is not None:
        kwargs["content_type"] = content_type
    return client.post("/pre", data=body, **kwargs)


# ---------------------------------------------------------------------------
# Core loader: selection is decided before schema loading, never by emptiness
# of the parsed result.
# ---------------------------------------------------------------------------


class CoreParser(core.Parser):
    def __init__(self, json_value=core.missing, form_value=core.missing,
                 fallback=core.missing, invalid_json=False):
        super().__init__()
        self._json = json_value
        self._form = form_value
        self._fallback = fallback
        self._invalid = invalid_json

    def load_json(self, req, schema):
        if self._invalid:
            raise json.JSONDecodeError("bad", doc="{x", pos=1)
        return self._json

    def load_form(self, req, schema):
        return self._form

    def load_fallback(self, req, schema):
        return self._fallback


def parse(parser):
    return parser.parse(HelloSchema(), mock.Mock(), location=LOCATION)


def test_no_body_uses_configured_fallback_suggestion():
    parser = CoreParser(fallback={"name": "Suggested"})
    assert parse(parser) == {"name": "Suggested"}
    assert parser.parsed_source == SOURCE_FALLBACK
    assert parser.parsed_location_data == {"name": "Suggested"}


def test_no_body_and_no_fallback_is_an_empty_body_not_a_missing_diagnostic():
    parser = CoreParser()
    assert parse(parser) == {"name": "World"}  # schema default fills the gap
    assert parser.parsed_source == SOURCE_EMPTY
    # an explicit/confirmed empty body is recorded, not a "not provided" marker
    assert parser.parsed_location_data == {}


def test_explicit_empty_json_object_is_preserved_and_not_replaced():
    parser = CoreParser(json_value={}, fallback={"name": "Suggested"})
    assert parse(parser) == {"name": "World"}
    assert parser.parsed_source == SOURCE_JSON
    assert parser.parsed_location_data == {}


def test_json_value_is_used_verbatim():
    parser = CoreParser(json_value={"name": "Fred"}, fallback={"name": "X"})
    assert parse(parser) == {"name": "Fred"}
    assert parser.parsed_source == SOURCE_JSON


def test_form_values_are_used_when_no_json_body_present():
    parser = CoreParser(form_value={"name": "Joe"}, fallback={"name": "X"})
    assert parse(parser) == {"name": "Joe"}
    assert parser.parsed_source == SOURCE_FORM


def test_invalid_json_raises_instead_of_silent_form_or_fallback_swap():
    parser = CoreParser(
        form_value={"name": "Joe"}, fallback={"name": "X"}, invalid_json=True
    )
    try:
        parse(parser)
    except json.JSONDecodeError as exc:
        assert exc.pos == 1  # the position is reported
    else:  # pragma: no cover - defensive
        raise AssertionError("invalid JSON must raise, not yield form data")


def test_empty_form_does_not_shadow_fallback():
    parser = CoreParser(form_value={}, fallback={"name": "Suggested"})
    assert parse(parser) == {"name": "Suggested"}
    assert parser.parsed_source == SOURCE_FALLBACK


def test_conflict_between_explicit_json_and_form_goes_to_application_hook():
    parser = CoreParser(json_value={}, form_value={"name": "Joe"})

    def rule(json_data, form_data, req, schema):
        return form_data, SOURCE_FORM

    parser.resolve_body_conflict = rule
    assert parse(parser) == {"name": "Joe"}
    assert parser.parsed_source == SOURCE_FORM


def test_conflict_default_honors_explicit_json_including_empty_object():
    parser = CoreParser(json_value={}, form_value={"name": "Joe"})
    assert parse(parser) == {"name": "World"}
    assert parser.parsed_source == SOURCE_JSON


def test_legacy_locations_keep_their_original_behavior():
    # the new provenance plumbing must not alter json/form/json_or_form output
    parser = CoreParser(json_value={"name": "Fred"})
    out = parser.parse(HelloSchema(), mock.Mock(), location="json")
    assert out == {"name": "Fred"}
    assert parser.parsed_source is None


def test_schema_default_is_distinguishable_from_a_whole_fallback_source():
    # The business body location adopts the fallback whole; a second,
    # non-business location only contributes a schema-level default. The two
    # mechanisms read back differently.
    class TwoSchema(Schema):
        name = fields.Str(load_default="World")
        page = fields.Int(load_default=1)

    parser = CoreParser(fallback={"name": "Suggested"})
    req = mock.Mock()
    body = parser.parse(TwoSchema(), req, location=LOCATION)
    assert body == {"name": "Suggested", "page": 1}
    assert parser.parsed_source == SOURCE_FALLBACK
    # the fallback supplied `name`; `page` was never in the adopted data and
    # was filled in by the schema, not by the fallback source
    assert parser.parsed_location_data == {"name": "Suggested"}
    assert "page" not in parser.parsed_location_data


def test_fallback_location_loader_is_registrable_as_a_named_location():
    parser = CoreParser()
    parser.location_loader("fallback")(lambda req, schema: {"name": "ViaLoader"})
    # using it directly returns the suggestion unchanged
    out = parser.parse(HelloSchema(), mock.Mock(), location="fallback")
    assert out == {"name": "ViaLoader"}


# ---------------------------------------------------------------------------
# Flask end-to-end: real media types and real JSON syntax errors.
# ---------------------------------------------------------------------------


def test_flask_no_body_returns_fallback_content_and_source():
    app = build_app(SuggestionParser(suggestion={"name": "Suggested"}))
    res = post(app)
    assert res.status_code == 200
    assert res.get_json() == {
        "data": {"name": "Suggested"},
        "source": SOURCE_FALLBACK,
    }


def test_flask_explicit_empty_json_is_confirmed_empty_not_missing():
    app = build_app(SuggestionParser(suggestion={"name": "Suggested"}))
    res = post(app, body=b"{}", content_type="application/json")
    assert res.status_code == 200
    body = res.get_json()
    assert body["data"] == {"name": "World"}
    assert body["source"] == SOURCE_JSON


def test_flask_form_body_is_reported_with_form_source():
    app = build_app(SuggestionParser(suggestion={"name": "Suggested"}))
    res = post(app, body={"name": "Joe"})
    assert res.status_code == 200
    assert res.get_json() == {"data": {"name": "Joe"}, "source": SOURCE_FORM}


def test_flask_malformed_json_reports_location_and_never_uses_form():
    app = build_app(SuggestionParser(suggestion={"name": "Suggested"}))
    res = post(
        app,
        body=b'{"name": "broken", }',
        content_type="application/json",
    )
    assert res.status_code == 400
    assert res.get_json() == {"json": ["Invalid JSON body."]}


def test_flask_mode_disabled_route_still_gets_schema_defaults():
    # a plain json location (mode not opted in) keeps the previous rule:
    # missing body -> {} -> schema default, with no fallback involvement
    parser = SuggestionParser(suggestion={"name": "Suggested"})
    app = Flask(__name__)
    app.config["TESTING"] = True

    @app.route("/plain", methods=["POST"])
    def plain():
        return parser.parse(HelloSchema(), location="json")

    @app.errorhandler(HTTPException)
    def handle_http(err):
        return err.data.get("messages", {"error": err.description}), err.code

    res = app.test_client().post("/plain")
    assert res.status_code == 200
    assert res.get_json() == {"name": "World"}
