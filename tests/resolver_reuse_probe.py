"""Standalone test entry for the response-scoped resolver reuse convention.

Runnable directly with the workspace interpreter::

    python tests/resolver_reuse_probe.py

It mirrors the catalog probe style (``record``/``finish``/GSB marker) and
exercises the construction-site scenarios from the task prompt:

* A (Ana) is read by a detail line and a row summary; B (Bo) is another
  company on the same page -> ``Ana, Bo, Ana`` fields with only two provider
  reads;
* the next independent round/request sees updated source data;
* the legacy no-cache path and context-selected languages keep working;
* a shared failed association is reported at both dependent positions while
  other companies/conditions are unaffected;
* every field use carries provenance to its real source relationship.
"""

import json
import os
import sys
from types import SimpleNamespace as NS


apps = []

from django.conf import settings  # noqa: E402

if not settings.configured:
    settings.configure(
        SECRET_KEY="offline-test",
        USE_TZ=True,
        TIME_ZONE="UTC",
        LANGUAGE_CODE="en-us",
        DEFAULT_AUTO_FIELD="django.db.models.AutoField",
        INSTALLED_APPS=["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions"] + apps,
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
        CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
        TEMPLATES=[
            {"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}
        ],
        ROOT_URLCONF=__name__,
    )
import django  # noqa: E402

django.setup()

from pydantic import ValidationError  # noqa: E402

from ninja import ResolverReuse, Schema, resolver  # noqa: E402


checks = {}


def record(name, value, expected):
    if name in checks:
        raise ValueError(name)
    checks[name] = {
        "actual": value,
        "expected": expected,
        "matches": value == expected,
    }


def finish():
    observed = json.dumps(checks, default=str, ensure_ascii=False, sort_keys=True)
    print("GSB_RESOLVER_REUSE_PROBE=" + observed, flush=True)
    failed = [name for name, check in checks.items() if not check["matches"]]
    if failed:
        print("FAILED CHECKS: " + ", ".join(failed), file=sys.stderr)
        return 1
    print("ALL CHECKS PASSED", flush=True)
    return 0


# --- Scenario 1: Ana / Bo / Ana with two provider reads --------------------

provider_calls = []
contact_data = {"Ana": "Ana", "Bo": "Bo"}


def contact_provider(key):
    provider_calls.append(key)
    return contact_data[key]


class Paper(Schema):
    contact: str

    @staticmethod
    def resolve_contact(obj):
        return contact_provider(obj.key)


def run_rows(keys, *, shared_store=True):
    provider_calls.clear()
    store = ResolverReuse() if shared_store else None
    context = {"resolver_reuse": store} if store is not None else None
    objects = [NS(key=key) for key in keys]
    fields = [Paper.model_validate(obj, context=context).contact for obj in objects]
    return fields, list(provider_calls), store


fields_main, calls_main, _ = run_rows(["Ana", "Ana"])
record("main", [fields_main, calls_main], [["Ana", "Ana"], ["Ana"]])

fields_edge, calls_edge, store_edge = run_rows(["Ana", "Bo", "Ana"])
record(
    "edge",
    [fields_edge, calls_edge],
    [["Ana", "Bo", "Ana"], ["Ana", "Bo"]],
)

# The same scenario through one aggregate response tree (the real HTTP shape).
provider_calls.clear()


class Page(Schema):
    papers: list[Paper]


aggregate_store = ResolverReuse()
page = Page.model_validate(
    {"papers": [NS(key="Ana"), NS(key="Bo"), NS(key="Ana")]},
    context={"resolver_reuse": aggregate_store},
)
record(
    "aggregate",
    [[p.contact for p in page.papers], list(provider_calls)],
    [["Ana", "Bo", "Ana"], ["Ana", "Bo"]],
)

# Next independent round sees the updated source value.
contact_data["Ana"] = "Ana-new-number"
fields_next, calls_next, _ = run_rows(["Ana"])
record("next_request_fresh", [fields_next, calls_next], [["Ana-new-number"], ["Ana"]])
contact_data["Ana"] = "Ana"

# Legacy default: no store -> resolver runs on every access.
fields_legacy, calls_legacy, _ = run_rows(["Ana", "Bo", "Ana"], shared_store=False)
record(
    "legacy_no_cache",
    [fields_legacy, calls_legacy],
    [["Ana", "Bo", "Ana"], ["Ana", "Bo", "Ana"]],
)

# Context-selected language is a distinct dependency and is not merged.
lang_calls = []


class LocalizedContact(Schema):
    contact: str

    @staticmethod
    def resolve_contact(obj, context):
        lang_calls.append(context["lang"])
        return {"en": "Ana", "zh": "安娜"}[context["lang"]]


lang_store = ResolverReuse()
lang_context = {"resolver_reuse": lang_store}
en = LocalizedContact.model_validate(NS(key="Ana"), context={**lang_context, "lang": "en"})
zh = LocalizedContact.model_validate(NS(key="Ana"), context={**lang_context, "lang": "zh"})
en_again = LocalizedContact.model_validate(
    NS(key="Ana"), context={**lang_context, "lang": "en"}
)
record(
    "context_language",
    [en.contact, zh.contact, en_again.contact, lang_calls],
    ["Ana", "安娜", "Ana", ["en", "zh"]],
)

# --- Scenario 2: shared association failure fans out to both dependents ---

assoc_calls = []
role_calls = []


def association_scope(getter):
    return ("contractor-association", getter._obj.company_id)


def load_association(company_id):
    assoc_calls.append(company_id)
    if company_id == "A":
        raise RuntimeError("common association query failed")
    return f"Contact-{company_id}"


class SideSummary(Schema):
    association: str

    @staticmethod
    @resolver(scope=association_scope, relation="contractor.association")
    def resolve_association(obj):
        return load_association(obj.company_id)


class DetailRow(Schema):
    association: str
    role_computed: str

    @staticmethod
    @resolver(scope=association_scope, relation="contractor.association")
    def resolve_association(obj):
        return load_association(obj.company_id)

    @staticmethod
    def resolve_role_computed(obj, context):
        role_calls.append(context["role"])
        return f"{obj.company_id}:{context['role']}"


class Document(Schema):
    summary: SideSummary
    detail: DetailRow
    stable_field: str


failure_store = ResolverReuse()
failure_context = {"resolver_reuse": failure_store, "role": "admin"}
failure_payload = {
    "summary": NS(company_id="A"),
    "detail": NS(company_id="A"),
    "stable_field": "continue",
}
failure_locs = None
failure_messages = []
try:
    Document.model_validate(failure_payload, context=failure_context)
except ValidationError as exc:
    failure_locs = [tuple(error["loc"]) for error in exc.errors()]
    failure_messages = [
        str(error["ctx"].get("error", ""))
        for error in exc.errors()
        if error["loc"][-1] == "association"
    ]

record(
    "failure_fanout",
    {
        "locs": failure_locs,
        "messages": failure_messages,
        "assoc_calls": list(assoc_calls),
        "role_calls": list(role_calls),
        "error_uses": [
            (item["field"], item["reused"], item["status"])
            for item in failure_store.accesses
            if item["field"] == "association"
        ],
    },
    {
        "locs": [("summary", "association"), ("detail", "association")],
        "messages": [
            "RuntimeError: common association query failed",
            "RuntimeError: common association query failed",
        ],
        "assoc_calls": ["A"],
        "role_calls": ["admin"],
        "error_uses": [
            ("association", False, "error"),
            ("association", True, "error"),
        ],
    },
)

# Another company's successful read is isolated from A's failure.
other_store = ResolverReuse()
doc_b = Document.model_validate(
    {
        "summary": NS(company_id="B"),
        "detail": NS(company_id="B"),
        "stable_field": "ok",
    },
    context={"resolver_reuse": other_store, "role": "editor"},
)
record(
    "other_company_isolated",
    [
        doc_b.summary.association,
        doc_b.detail.association,
        doc_b.detail.role_computed,
        assoc_calls[-1],
    ],
    ["Contact-B", "Contact-B", "B:editor", "B"],
)

# A different condition/context triggers a fresh read instead of reusing failure.
condition_store = ResolverReuse()
condition_calls_before = len(assoc_calls)
try:
    Document.model_validate(
        failure_payload,
        context={
            "resolver_reuse": condition_store,
            "role": "admin",
            "condition": "recheck",
        },
    )
except ValidationError:
    pass
record(
    "condition_retry",
    assoc_calls[condition_calls_before:],
    ["A"],
)

# Provenance: every contact use confirms the real source relationship.
provenance = store_edge.provenance()
record(
    "provenance",
    [
        [(item["field"], item["origin"]["relation"], item["reused"]) for item in provenance],
        [item["use_source"]["identity"][-1] for item in provenance],
    ],
    [
        [
            ("contact", "Paper.contact", False),
            ("contact", "Paper.contact", False),
            ("contact", "Paper.contact", True),
        ],
        ["Ana", "Bo", "Ana"],
    ],
)

sys.exit(finish())
