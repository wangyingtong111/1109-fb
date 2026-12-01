"""Tests for the application-configurable, response-scoped resolver reuse.

These tests are the "test entry" for the construction-site document scenario:
the same contractor contact is read from a detail line and a row summary, a
second company on the page has its own contact, and the reuse convention must
share only truly identical reads inside one response round while keeping the
legacy no-cache behaviour and context-dependent resolvers intact.
"""

import json
from types import SimpleNamespace as NS

import pytest
from django.test import override_settings
from pydantic import ValidationError

from ninja import NinjaAPI, ResolverReuse, Schema, build_resolver_reuse, resolver
from ninja.testing import TestClient


# ---------------------------------------------------------------------------
# Fixtures / counting providers
# ---------------------------------------------------------------------------


class ContactProvider:
    """Counting stand-in for the existing contractor-contact data source."""

    def __init__(self, data=None):
        self.data = dict(data or {"A": "Ana", "B": "Bo"})
        self.calls: list[str] = []

    def fetch(self, key):
        self.calls.append(key)
        return self.data[key]


def make_paper_schema(provider: ContactProvider, *, reuse=None, scope=None):
    options = {}
    if reuse is not None or scope is not None:
        options = {"reuse": reuse, "scope": scope}

    class Paper(Schema):
        contact: str

        @staticmethod
        @resolver(**options)
        def resolve_contact(obj):
            return provider.fetch(obj.key)

    return Paper


# ---------------------------------------------------------------------------
# 1. Legacy behaviour is unchanged unless the convention is enabled
# ---------------------------------------------------------------------------


def test_legacy_default_resolver_runs_on_every_access():
    provider = ContactProvider()
    Paper = make_paper_schema(provider)
    a, b = NS(key="A"), NS(key="B")

    contacts = [Paper.model_validate(obj).contact for obj in (a, b, a)]

    assert contacts == ["Ana", "Bo", "Ana"]
    # No reuse store is active: the repeated A is read from the source twice.
    assert provider.calls == ["A", "B", "A"]


def test_context_based_language_still_works_without_reuse():
    calls = []

    class Localized(Schema):
        text: str

        @staticmethod
        def resolve_text(obj, context):
            calls.append(context["lang"])
            return {"en": "Hello", "zh": "你好"}[context["lang"]]

    assert Localized.model_validate(NS(), context={"lang": "en"}).text == "Hello"
    assert Localized.model_validate(NS(), context={"lang": "zh"}).text == "你好"
    assert calls == ["en", "zh"]


# ---------------------------------------------------------------------------
# 2. Core scenario: Ana, Bo, Ana with only two provider reads
# ---------------------------------------------------------------------------


def test_response_round_shares_identical_contact_read():
    provider = ContactProvider()
    Paper = make_paper_schema(provider)

    class AggregatePage(Schema):
        papers: list[Paper]

    reuse = ResolverReuse()
    a, b = NS(key="A"), NS(key="B")
    page = AggregatePage.model_validate(
        {"papers": [a, b, a]}, context={"resolver_reuse": reuse}
    )

    assert [paper.contact for paper in page.papers] == ["Ana", "Bo", "Ana"]
    # A and B are each fetched once; the repeated A reuses the round result.
    assert provider.calls == ["A", "B"]
    assert reuse.call_count == 2

    trace = reuse.provenance()
    assert [(item["field"], item["reused"], item["status"]) for item in trace] == [
        ("contact", False, "ok"),  # A first read (detail)
        ("contact", False, "ok"),  # B own company
        ("contact", True, "ok"),  # A repeated (summary / duplicate detail)
    ]
    # Every use can be traced to the real source relationship it came from.
    a_uses = [item for item in trace if item["use_source"]["identity"][-1] == "A"]
    assert len(a_uses) == 2
    assert all(item["origin"]["source"]["identity"][-1] == "A" for item in a_uses)
    assert all(item["relation"] == "Paper.contact" for item in trace)
    json.dumps(trace, default=str, ensure_ascii=False)


def test_shared_store_deduplicates_across_separate_validations():
    """The probe-style entry validates each row separately but shares one round."""
    provider = ContactProvider()
    Paper = make_paper_schema(provider)
    reuse = ResolverReuse()
    a, b = NS(key="A"), NS(key="B")
    context = {"resolver_reuse": reuse}

    contacts = [
        Paper.model_validate(obj, context=context).contact for obj in (a, b, a)
    ]

    assert contacts == ["Ana", "Bo", "Ana"]
    assert provider.calls == ["A", "B"]
    assert reuse.call_count == 2


def test_reuse_is_scoped_to_the_round_and_next_request_sees_new_data():
    provider = ContactProvider(data={"A": "Ana", "B": "Bo"})
    Paper = make_paper_schema(provider)

    first_round = ResolverReuse()
    a = NS(key="A")
    first = Paper.model_validate(a, context={"resolver_reuse": first_round})
    assert first.contact == "Ana"
    assert provider.calls == ["A"]

    # The contractor's contact changes in the source data (new phone/name).
    provider.data["A"] = "Ana-新号码"

    # A new independent request/round gets a fresh store and reads the change.
    second_round = ResolverReuse()
    second = Paper.model_validate(a, context={"resolver_reuse": second_round})
    assert second.contact == "Ana-新号码"
    assert provider.calls == ["A", "A"]

    # The finished round still reports the value it actually resolved.
    cached_entry = next(iter(first_round._entries.values()))
    assert cached_entry.value == "Ana"


def test_context_language_dimension_is_not_merged():
    calls = []

    class LocalizedContact(Schema):
        contact: str

        @staticmethod
        def resolve_contact(obj, context):
            calls.append(context["lang"])
            return {"en": "Ana", "zh": "安娜"}[context["lang"]]

    reuse = ResolverReuse()
    ctx_en = {"resolver_reuse": reuse, "lang": "en"}
    ctx_zh = {"resolver_reuse": reuse, "lang": "zh"}
    source = NS(key="A")

    en_1 = LocalizedContact.model_validate(source, context=ctx_en)
    zh_1 = LocalizedContact.model_validate(source, context=ctx_zh)
    en_2 = LocalizedContact.model_validate(source, context=ctx_en)

    assert (en_1.contact, zh_1.contact, en_2.contact) == ("Ana", "安娜", "Ana")
    # Different language contexts are distinct dependencies; the identical
    # English re-read within the same round is reused.
    assert calls == ["en", "zh"]


# ---------------------------------------------------------------------------
# 3. Application wiring through NinjaAPI / TestClient
# ---------------------------------------------------------------------------


def _build_document_api(provider: ContactProvider, *, reuse_option, lang_header=False):
    api = NinjaAPI(
        urls_namespace=f"reuse-{id(provider)}-{reuse_option}",
        resolver_reuse=reuse_option,
    )

    class ContactRow(Schema):
        contact: str

        @staticmethod
        def resolve_contact(obj, context=None):
            if lang_header and context is not None:
                lang = context["request"].headers.get("x-lang", "en")
                name = provider.fetch(obj.key)
                return {"en": name, "zh": f"{name}-ZH"}[lang]
            return provider.fetch(obj.key)

    class DocumentResponse(Schema):
        rows: list[ContactRow]

    @api.get("/document", response=DocumentResponse)
    def document(request):
        a, b = NS(key="A"), NS(key="B")
        # Detail lines and the current row summary both carry A; B is the
        # other company on the same page.
        return {"rows": [a, b, a]}

    return api


def test_ninja_api_enables_per_response_reuse_and_counts_provider():
    provider = ContactProvider()
    api = _build_document_api(provider, reuse_option=True)
    client = TestClient(api)

    before = len(provider.calls)
    response = client.get("/document")
    assert response.status_code == 200, response.content
    assert response.json() == {
        "rows": [{"contact": "Ana"}, {"contact": "Bo"}, {"contact": "Ana"}]
    }
    # Two companies -> two provider reads despite three response fields.
    assert provider.calls[before:] == ["A", "B"]

    # Next independent request sees updated source data and reads again.
    provider.data["A"] = "Ana-2"
    before = len(provider.calls)
    second = client.get("/document")
    assert second.status_code == 200, second.content
    assert second.json()["rows"][0]["contact"] == "Ana-2"
    assert second.json()["rows"][2]["contact"] == "Ana-2"
    assert provider.calls[before:] == ["A", "B"]


def test_ninja_api_off_keeps_legacy_no_cache_over_http():
    provider = ContactProvider()
    api = _build_document_api(provider, reuse_option="off")
    client = TestClient(api)

    before = len(provider.calls)
    response = client.get("/document")
    assert response.status_code == 200, response.content
    assert response.json() == {
        "rows": [{"contact": "Ana"}, {"contact": "Bo"}, {"contact": "Ana"}]
    }
    # Legacy path: the repeated A is fetched once per field occurrence.
    assert provider.calls[before:] == ["A", "B", "A"]


def test_http_context_language_still_selects_result_with_reuse_on():
    provider = ContactProvider()
    api = _build_document_api(provider, reuse_option=True, lang_header=True)
    client = TestClient(api)

    zh = client.get("/document", headers={"X-Lang": "zh"})
    assert zh.status_code == 200, zh.content
    assert [row["contact"] for row in zh.json()["rows"]] == [
        "Ana-ZH",
        "Bo-ZH",
        "Ana-ZH",
    ]
    assert provider.calls == ["A", "B"]

    en = client.get("/document", headers={"X-Lang": "en"})
    assert [row["contact"] for row in en.json()["rows"]] == ["Ana", "Bo", "Ana"]
    # A new request/context round re-reads; language did not merge values.
    assert provider.calls == ["A", "B", "A", "B"]


def test_schema_class_level_opt_in_works_for_one_validation_tree():
    provider = ContactProvider()

    class OptInPaper(Schema):
        resolver_reuse = True
        contact: str

        @staticmethod
        def resolve_contact(obj):
            return provider.fetch(obj.key)

    class OptInPage(Schema):
        resolver_reuse = True
        papers: list[OptInPaper]

    page = OptInPage.model_validate({"papers": [NS(key="A"), NS(key="B"), NS(key="A")]})
    assert [p.contact for p in page.papers] == ["Ana", "Bo", "Ana"]
    assert provider.calls == ["A", "B"]


# ---------------------------------------------------------------------------
# 4. Custom resolver owns its scope / reuse boundary
# ---------------------------------------------------------------------------


def test_resolver_scope_shares_same_association_across_schema_sites():
    calls = []

    def association_scope(getter):
        # The resolver selects the real relationship boundary: the contractor
        # association identified by company id, independent of the schema/field
        # position that reads it.
        return ("contractor-association", getter._obj.company_id)

    def load_association(company_id):
        calls.append(company_id)
        return f"Contact-{company_id}"

    class SideSummary(Schema):
        association: str

        @staticmethod
        @resolver(scope=association_scope, relation="contractor.association")
        def resolve_association(obj):
            return load_association(obj.company_id)

    class DetailRow(Schema):
        association: str

        @staticmethod
        @resolver(scope=association_scope, relation="contractor.association")
        def resolve_association(obj):
            return load_association(obj.company_id)

    class Document(Schema):
        summary: SideSummary
        detail: DetailRow

    reuse = ResolverReuse()
    doc = Document.model_validate(
        {"summary": NS(company_id="A"), "detail": NS(company_id="A")},
        context={"resolver_reuse": reuse},
    )

    assert doc.summary.association == "Contact-A"
    assert doc.detail.association == "Contact-A"
    assert calls == ["A"]
    assert reuse.call_count == 1
    assert all(item["relation"] == "contractor.association" for item in reuse.accesses)


def test_resolver_reuse_false_lets_custom_resolver_own_its_cache():
    provider = ContactProvider()
    resolver_cache: dict[str, str] = {}

    class CustomPaper(Schema):
        contact: str

        @staticmethod
        @resolver(reuse=False)
        def resolve_contact(obj):
            # The custom resolver already chose its own scope (business key)
            # and its own cache; the framework must stay out of the way.
            if obj.key not in resolver_cache:
                resolver_cache[obj.key] = provider.fetch(obj.key)
            return resolver_cache[obj.key]

    reuse = ResolverReuse()
    context = {"resolver_reuse": reuse}
    a, b = NS(key="A"), NS(key="B")
    contacts = [
        CustomPaper.model_validate(obj, context=context).contact
        for obj in (a, b, a)
    ]

    assert contacts == ["Ana", "Bo", "Ana"]
    assert provider.calls == ["A", "B"]
    # Framework reuse was bypassed entirely for this resolver.
    assert reuse.accesses == []


def test_resolver_key_provider_defines_full_boundary():
    calls = []

    class SharedRead(Schema):
        value: str

        @staticmethod
        @resolver(key=lambda getter: ("shared-dependency", getter._obj.rid))
        def resolve_value(obj):
            calls.append(obj.rid)
            return f"v-{obj.rid}"

    class Holder(Schema):
        first: SharedRead
        second: SharedRead

    reuse = ResolverReuse()
    same_relation = NS(rid="R1")
    holder = Holder.model_validate(
        {"first": same_relation, "second": NS(rid="R1")},
        context={"resolver_reuse": reuse},
    )
    assert holder.first.value == "v-R1"
    assert holder.second.value == "v-R1"
    assert calls == ["R1"]


# ---------------------------------------------------------------------------
# 5. Failure semantics: fan-out, position retention, scoped isolation
# ---------------------------------------------------------------------------


class _FailureWorld:
    def __init__(self, fail_ids=("A",)):
        self.calls: list[str] = []
        self.fail_ids = set(fail_ids)
        self.role_calls: list[str] = []
        self.lazy_calls = 0

    def association_scope(self, getter):
        return ("contractor-association", getter._obj.company_id)

    def load_association(self, company_id):
        self.calls.append(company_id)
        if company_id in self.fail_ids:
            raise RuntimeError(f"association query failed for {company_id}")
        return f"Contact-{company_id}"

    def build_schemas(self):
        world = self

        class SideSummary(Schema):
            association: str

            @staticmethod
            @resolver(
                scope=world.association_scope,
                relation="contractor.association",
            )
            def resolve_association(obj):
                return world.load_association(obj.company_id)

        class DetailRow(Schema):
            association: str
            role_computed: str

            @staticmethod
            @resolver(
                scope=world.association_scope,
                relation="contractor.association",
            )
            def resolve_association(obj):
                return world.load_association(obj.company_id)

            @staticmethod
            def resolve_role_computed(obj, context):
                world.role_calls.append(context["role"])
                return f"{obj.company_id}:{context['role']}"

        class Document(Schema):
            summary: SideSummary
            detail: DetailRow
            stable_field: str

        class IndependentPart(Schema):
            stable_field: str

        class NeverUsed(Schema):
            only_here: str

            @staticmethod
            def resolve_only_here(obj):
                world.lazy_calls += 1
                return "never"

        return Document, SideSummary, DetailRow, IndependentPart, NeverUsed


def test_failed_common_read_marks_both_dependents_and_keeps_others_output():
    world = _FailureWorld(fail_ids=("A",))
    Document, SideSummary, DetailRow, IndependentPart, NeverUsed = (
        world.build_schemas()
    )
    reuse = ResolverReuse()
    context = {"resolver_reuse": reuse, "role": "admin"}
    payload = {
        "summary": NS(company_id="A"),
        "detail": NS(company_id="A"),
        "stable_field": "continue",
    }

    with pytest.raises(ValidationError) as exc_info:
        Document.model_validate(payload, context=context)

    locs = [tuple(error["loc"]) for error in exc_info.value.errors()]
    assert ("summary", "association") in locs
    assert ("detail", "association") in locs
    for error in exc_info.value.errors():
        if error["loc"][-1] == "association":
            assert "association query failed for A" in str(error["ctx"]["error"])

    # The common one-time query ran exactly once; both sites share its failure.
    assert world.calls == ["A"]
    # The role-selected computation on the detail still runs with current role.
    assert world.role_calls == ["admin"]
    # The unused resolver is never triggered (no eager pre-resolution).
    assert world.lazy_calls == 0

    statuses = [(a["field"], a["reused"], a["status"]) for a in reuse.accesses]
    assert ("association", False, "error") in statuses
    assert ("association", True, "error") in statuses

    # Non-dependent fields/sections keep producing output through the same
    # round store when the application assembles the response section by
    # section (the business positions of failed reads are retained as errors).
    independent = IndependentPart.model_validate(
        {"stable_field": "continue"}, context=context
    )
    assert independent.stable_field == "continue"

    section_errors = {}
    for name, schema, obj in (
        ("summary", SideSummary, NS(company_id="A")),
        ("detail", DetailRow, NS(company_id="A")),
    ):
        try:
            schema.model_validate(obj, context=context)
        except ValidationError as section_exc:
            section_errors[name] = [
                tuple(e["loc"]) for e in section_exc.errors()
            ]
    assert section_errors == {"summary": [("association",)], "detail": [("association",)]}
    # Re-invoking the same round reuses the identical failed dependency and
    # does not issue another provider read.
    assert world.calls == ["A"]


def test_failure_is_not_cached_for_other_company_or_condition():
    world = _FailureWorld(fail_ids=("A",))
    Document, _, _, _, _ = world.build_schemas()

    # Company B has its own successful association; it must not see A's failure.
    reuse_b = ResolverReuse()
    doc_b = Document.model_validate(
        {
            "summary": NS(company_id="B"),
            "detail": NS(company_id="B"),
            "stable_field": "ok",
        },
        context={"resolver_reuse": reuse_b, "role": "editor"},
    )
    assert doc_b.summary.association == "Contact-B"
    assert doc_b.detail.association == "Contact-B"
    assert doc_b.detail.role_computed == "B:editor"
    # The scope-selected association is shared by the summary and detail sites.
    assert world.calls == ["B"]

    # The failed A read under one condition runs once for both dependent sites.
    reuse_cond = ResolverReuse()
    base_context = {"resolver_reuse": reuse_cond, "role": "admin"}
    with pytest.raises(ValidationError):
        Document.model_validate(
            {
                "summary": NS(company_id="A"),
                "detail": NS(company_id="A"),
                "stable_field": "ok",
            },
            context=base_context,
        )
    assert world.calls == ["B", "A"]

    # An identical re-invocation with the same round context reuses the
    # memoized failure (no extra provider call).
    with pytest.raises(ValidationError):
        Document.model_validate(
            {
                "summary": NS(company_id="A"),
                "detail": NS(company_id="A"),
                "stable_field": "ok",
            },
            context=dict(base_context),
        )
    assert world.calls == ["B", "A"]

    # A read triggered under another condition/context is a genuinely
    # different dependency: it must not take the cached failure as its result.
    with pytest.raises(ValidationError):
        Document.model_validate(
            {
                "summary": NS(company_id="A"),
                "detail": NS(company_id="A"),
                "stable_field": "ok",
            },
            context={**base_context, "condition": "recheck"},
        )
    assert world.calls == ["B", "A", "A"]


def test_failed_entry_keeps_business_position_against_other_success():
    """A failed item at position 0 must not be overwritten by company B's OK."""
    attempts: list[str] = []

    def flaky_contact(key):
        attempts.append(key)
        if key == "A":
            raise RuntimeError("A read failed")
        return {"B": "Bo"}[key]

    class FlakyPaper(Schema):
        contact: str

        @staticmethod
        def resolve_contact(obj):
            return flaky_contact(obj.key)

    reuse = ResolverReuse()

    class MixedPage(Schema):
        rows: list[FlakyPaper]

    with pytest.raises(ValidationError) as exc_info:
        MixedPage.model_validate(
            {"rows": [NS(key="A"), NS(key="B"), NS(key="A")]},
            context={"resolver_reuse": reuse},
        )
    locs = [tuple(e["loc"]) for e in exc_info.value.errors()]
    # Both A positions keep their own business locations; B succeeds silently
    # as a sibling field/row and never replaces A's failure.
    assert ("rows", 0, "contact") in locs
    assert ("rows", 2, "contact") in locs
    assert all(("rows", 1, "contact") not in loc for loc in locs)
    # Default key binds the resolver + source identity, so the two A rows are
    # the same dependency within the round: the failing A read runs once and
    # its failure is replayed at position 2; B runs once and succeeds.
    assert attempts == ["A", "B"]
    assert reuse.call_count == 2


def test_django_setting_enables_reuse_without_api_argument():
    provider = ContactProvider()

    class ContactRow(Schema):
        contact: str

        @staticmethod
        def resolve_contact(obj):
            return provider.fetch(obj.key)

    class DocumentResponse(Schema):
        rows: list[ContactRow]

    api = NinjaAPI(urls_namespace="reuse-via-django-setting")

    @api.get("/document", response=DocumentResponse)
    def document(request):
        return {"rows": [NS(key="A"), NS(key="B"), NS(key="A")]}

    client = TestClient(api)

    # Default setting (off): legacy every-access behaviour.
    before = len(provider.calls)
    response = client.get("/document")
    assert response.status_code == 200, response.content
    assert provider.calls[before:] == ["A", "B", "A"]

    # The application configuration switch turns the convention on for the
    # whole API even though NinjaAPI received no resolver_reuse argument.
    with override_settings(NINJA_RESOLVER_REUSE=True):
        before = len(provider.calls)
        response = client.get("/document")
        assert response.status_code == 200, response.content
        assert response.json() == {
            "rows": [{"contact": "Ana"}, {"contact": "Bo"}, {"contact": "Ana"}]
        }
        assert provider.calls[before:] == ["A", "B"]

    # After the override is removed the process-wide setting reloads to off.
    before = len(provider.calls)
    response = client.get("/document")
    assert response.status_code == 200, response.content
    assert provider.calls[before:] == ["A", "B", "A"]


def test_build_resolver_reuse_options():
    assert build_resolver_reuse(None) is None
    assert build_resolver_reuse(False) is None
    assert build_resolver_reuse("off") is None
    assert isinstance(build_resolver_reuse(True), ResolverReuse)
    assert isinstance(build_resolver_reuse("response"), ResolverReuse)

    factory_store = ResolverReuse()
    assert build_resolver_reuse(lambda: factory_store) is factory_store
    assert build_resolver_reuse(lambda: object()) is None
