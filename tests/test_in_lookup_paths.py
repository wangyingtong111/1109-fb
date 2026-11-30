from django.db.models import F, Q

import pytest

from djmoney.money import Money

from .testapp.models import Bill, BillLine


@pytest.fixture
def bills(db):
    eur_line = BillLine.objects.create(offer=Money(8, "EUR"))
    jpy_line = BillLine.objects.create(offer=Money(8, "JPY"))
    usd_line = BillLine.objects.create(offer=Money(9, "USD"))

    return {
        "eur": Bill.objects.create(line=eur_line, fee=Money(8, "EUR"), status="open"),
        "jpy": Bill.objects.create(line=jpy_line, fee=Money(8, "USD"), status="paid"),
        "usd": Bill.objects.create(line=usd_line, fee=Money(9, "USD"), status="paid"),
        "missing_line": Bill.objects.create(line=None, fee=Money(10, "USD"), status="open"),
    }


def _mixed_candidates():
    return [Money(8, "EUR"), F("fee")]


@pytest.mark.django_db
def test_related_in_lookup_mixes_money_and_expression(bills):
    queryset = Bill.objects.filter(line__offer__in=_mixed_candidates()).order_by("pk")

    assert list(queryset) == [bills["eur"], bills["usd"]]

    sql = str(queryset.query)
    assert '"testapp_billline"."offer"' in sql
    assert '"testapp_billline"."offer_currency_code"' in sql
    assert '"testapp_bill"."fee_currency_code"' in sql
    assert '"testapp_billline"."offer_currency"' not in sql


@pytest.mark.django_db
def test_related_in_lookup_keeps_numeric_candidates_amount_only(bills):
    queryset = Bill.objects.filter(line__offer__in=[8]).order_by("pk")

    assert list(queryset) == [bills["eur"], bills["jpy"]]
    assert '"testapp_billline"."offer_currency_code"' not in str(queryset.query)


@pytest.mark.django_db
def test_related_in_lookup_is_grouped_when_negated(bills):
    queryset = Bill.objects.filter(~Q(line__offer__in=_mixed_candidates())).order_by("pk")

    assert list(queryset) == [bills["jpy"], bills["missing_line"]]
    sql = str(queryset.query)
    assert "WHERE NOT ((" in sql
    assert " OR " in sql


@pytest.mark.django_db
def test_related_in_lookup_is_grouped_in_or(bills):
    queryset = Bill.objects.filter(Q(line__offer__in=_mixed_candidates()) | Q(status="open")).order_by("pk")

    assert list(queryset) == [bills["eur"], bills["usd"], bills["missing_line"]]
    assert " OR " in str(queryset.query)


@pytest.mark.django_db
def test_related_in_lookup_reuses_relation_path(bills):
    candidates = _mixed_candidates()
    queryset = Bill.objects.filter(Q(line__offer__in=candidates) | Q(line__offer__in=candidates)).order_by("pk")

    assert list(queryset) == [bills["eur"], bills["usd"]]
    assert list(queryset.query.alias_map) == ["testapp_bill", "testapp_billline"]
