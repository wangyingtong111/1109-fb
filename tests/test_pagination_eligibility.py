import asyncio
from urllib.parse import parse_qs, urlsplit

import pytest
from django.test import RequestFactory

from ninja import NinjaAPI
from ninja.pagination import (
    EligibilityDecision,
    EligibilityPageError,
    EligibilityPagination,
    paginate,
)
from ninja.testing import TestClient

request_factory = RequestFactory()


def next_cursor(response):
    query = parse_qs(urlsplit(response["next"]).query)
    return query["cursor"][0]


def page(paginator, values, **params):
    return paginator.paginate_queryset(
        values,
        paginator.Input(**params),
        request_factory.get("/items"),
    )


def test_page_size_counts_eligible_items_and_exact_count():
    paginator = EligibilityPagination(resolver=lambda item: item != "B")

    response = page(paginator, ["A", "B", "C"], limit=2)

    assert response["items"] == ["A", "C"]
    assert response["count"] == 2
    assert response["count_status"] == "exact"
    assert response["count_rule"]["accepted"] == 2
    assert response["count_rule"]["rejected"] == 1
    assert response["errors"] == []
    assert response["next"] is None


def test_continuation_does_not_repeat_last_delivered_item():
    paginator = EligibilityPagination(resolver=lambda item: item != "B")
    values = ["A", "B", "C", "D"]

    first = page(paginator, values, limit=2)
    assert first["items"] == ["A", "C"]
    assert first["count"] is None
    assert first["count_status"] == "unknown"

    second = page(paginator, values, limit=2, cursor=next_cursor(first))
    assert second["items"] == ["D"]
    assert second["count"] == 3
    assert second["count_status"] == "exact"
    assert second["next"] is None

    third = page(paginator, values, limit=2, cursor=next_cursor(first))
    assert third["items"] == ["D"]


def test_continuation_does_not_call_resolver_for_checked_items_again():
    calls = []

    def resolver(item):
        calls.append(item)
        return item != "B"

    paginator = EligibilityPagination(resolver=resolver)
    values = ["A", "B", "C", "D"]

    first = page(paginator, values, limit=2)
    page(paginator, values, limit=2, cursor=next_cursor(first))

    assert calls == ["A", "B", "C", "D"]


def test_cached_business_entry_is_reused_within_a_page():
    calls = []

    def resolver(item):
        calls.append(item["id"])
        return True

    paginator = EligibilityPagination(resolver=resolver)
    values = [{"id": 1}, {"id": 1}]

    response = page(paginator, values, limit=2)

    assert response["items"] == values
    assert response["count"] == 2
    assert calls == [1]


def test_resolver_object_can_expose_resolve_method_and_metadata():
    class Resolver:
        rule_name = "object-resolver"
        version = "v1"

        def resolve(self, item, request):
            return item != "B"

    paginator = EligibilityPagination(resolver=Resolver())
    response = page(paginator, ["A", "B", "C"], limit=2)

    assert response["items"] == ["A", "C"]
    assert response["count_rule"]["name"] == "object-resolver"
    assert response["count_rule"]["version"] == "v1"


def test_max_scan_keeps_work_bounded_and_count_unknown():
    calls = []

    def resolver(item):
        calls.append(item)
        return item == "D"

    paginator = EligibilityPagination(resolver=resolver, max_scan=2)
    values = ["A", "B", "C", "D"]

    first = page(paginator, values, limit=2)
    assert first["items"] == []
    assert first["count"] is None
    assert first["count_status"] == "unknown"
    assert first["next"] is not None
    assert first["count_rule"]["checked"] == 2
    assert first["count_rule"]["unchecked"] == 2

    second = page(paginator, values, limit=2, cursor=next_cursor(first))
    assert second["items"] == ["D"]
    assert second["count"] == 1
    assert second["count_status"] == "exact"
    assert calls == ["A", "B", "C", "D"]


def test_invalid_item_can_be_collected_with_its_source_error_path():
    def resolver(item):
        if item == "B":
            return EligibilityDecision.invalid(
                "broken payload", path=["source", 1, "payload"]
            )
        return True

    paginator = EligibilityPagination(resolver=resolver)
    response = page(paginator, ["A", "B", "C"], limit=5)

    assert response["items"] == ["A", "C"]
    assert response["count"] == 2
    assert response["count_status"] == "exact"
    assert response["count_rule"]["invalid"] == 1
    assert len(response["errors"]) == 1
    assert response["errors"][0]["source_index"] == 1
    assert response["errors"][0]["path"] == ["source", 1, "payload"]


def test_invalid_item_can_stop_the_page():
    def resolver(item):
        if item == "B":
            return EligibilityDecision.invalid("broken payload")
        return True

    paginator = EligibilityPagination(resolver=resolver, on_invalid="stop")
    response = page(paginator, ["A", "B", "C"], limit=5)

    assert response["items"] == ["A"]
    assert response["count"] is None
    assert response["count_status"] == "unknown"
    assert response["next"] is None
    assert len(response["errors"]) == 1
    assert response["errors"][0]["source_index"] == 1


def test_invalid_item_can_raise_the_page_error():
    def resolver(item):
        if item == "B":
            raise ValueError("broken payload")
        return True

    paginator = EligibilityPagination(resolver=resolver, on_invalid="raise")

    with pytest.raises(EligibilityPageError) as exc:
        page(paginator, ["A", "B", "C"], limit=5)

    assert exc.value.issue.source_index == 1
    assert "broken payload" in exc.value.issue.message


def test_old_continuation_keeps_decisions_until_a_new_version_is_used():
    class Resolver:
        def __init__(self):
            self.version = "v1"
            self.hidden = {"B"}

        def __call__(self, item):
            return item not in self.hidden

    resolver = Resolver()
    paginator = EligibilityPagination(resolver=resolver, rule="deliverable")
    values = ["A", "B", "C", "D"]

    first = page(paginator, values, limit=2)
    assert first["items"] == ["A", "C"]
    assert first["count_rule"]["version"] == "v1"

    resolver.hidden = set()
    resolver.version = "v2"

    old_version = page(paginator, values, limit=2, cursor=next_cursor(first))
    assert old_version["items"] == ["D"]
    assert old_version["count"] == 3
    assert old_version["count_rule"]["version"] == "v1"
    assert old_version["count_rule"]["rejected"] == 1

    new_version = page(paginator, values, limit=2)
    assert new_version["items"] == ["A", "B"]
    assert new_version["count"] is None
    assert new_version["count_rule"]["version"] == "v2"


def test_matching_reported_counts_make_count_exact_without_scanning_to_end():
    def counts(source, request):
        return {
            "accepted": 3,
            "rejected": 1,
            "invalid": 0,
            "rule": "deliverable",
            "version": "v1",
        }

    paginator = EligibilityPagination(
        resolver=lambda item: item != "B",
        rule="deliverable",
        version="v1",
        count_provider=counts,
    )

    response = page(paginator, ["A", "B", "C", "D"], limit=2)

    assert response["items"] == ["A", "C"]
    assert response["count"] == 3
    assert response["count_status"] == "exact"
    assert response["count_rule"]["accepted"] == 3
    assert response["count_rule"]["rejected"] == 1
    assert response["count_rule"]["reported_version"] == "v1"


def test_reported_counts_from_another_rule_version_are_not_trusted():
    paginator = EligibilityPagination(
        resolver=lambda item: item != "B",
        rule="deliverable",
        version="v2",
        count_provider=lambda source: {
            "accepted": 3,
            "rejected": 1,
            "version": "v1",
        },
    )

    response = page(paginator, ["A", "B", "C", "D"], limit=2)

    assert response["count"] is None
    assert response["count_status"] == "unknown"
    assert response["count_rule"]["reported_version"] == "v1"


def test_paginated_operation_uses_the_same_contract():
    api = NinjaAPI()

    @api.get("/items", response=list[str])
    @paginate(EligibilityPagination, resolver=lambda item: item != "B")
    def items(request):
        return ["A", "B", "C"]

    response = TestClient(api).get("/items?limit=2")

    assert response.status_code == 200
    data = response.json()
    assert data["items"] == ["A", "C"]
    assert data["count"] == 2
    assert data["count_status"] == "exact"


def test_async_eligibility_pagination():
    async def run():
        async def resolver(item):
            return item != "B"

        paginator = EligibilityPagination(resolver=resolver)
        response = await paginator.apaginate_queryset(
            ["A", "B", "C"],
            paginator.Input(limit=2),
            request_factory.get("/items"),
        )

        assert response["items"] == ["A", "C"]
        assert response["count"] == 2
        assert response["count_status"] == "exact"

    asyncio.run(run())
