from django.db.models import Q

import pytest

from djmoney.money import Money

from .testapp.models import ModelWithVanillaMoneyField


pytestmark = pytest.mark.django_db


@pytest.fixture
def quotes():
    a = ModelWithVanillaMoneyField.objects.create(money=Money(10, "USD"))
    b = ModelWithVanillaMoneyField.objects.create(money=Money(20, "EUR"))
    return a, b


def test_empty_in_alone(quotes):
    assert ModelWithVanillaMoneyField.objects.filter(money__in=[]).count() == 0
    assert ModelWithVanillaMoneyField.objects.filter(money__in=iter([])).count() == 0


def test_empty_in_or(quotes):
    a, _ = quotes
    q = Q(money__in=[]) | Q(pk=a.pk)
    assert list(ModelWithVanillaMoneyField.objects.filter(q).values_list("pk", flat=True)) == [a.pk]


def test_empty_in_and(quotes):
    a, _ = quotes
    q = Q(money__in=[]) & Q(pk=a.pk)
    assert ModelWithVanillaMoneyField.objects.filter(q).count() == 0


def test_empty_in_negated(quotes):
    assert ModelWithVanillaMoneyField.objects.filter(~Q(money__in=[])).count() == 2
    assert ModelWithVanillaMoneyField.objects.exclude(money__in=[]).count() == 2


def test_empty_in_q_reuse(quotes):
    q = Q(money__in=[])
    assert ModelWithVanillaMoneyField.objects.filter(q).count() == 0
    assert ModelWithVanillaMoneyField.objects.filter(q).count() == 0


def test_nonempty_in_iterator_q_reuse(quotes):
    q = Q(money__in=iter([Money(10, "USD")]))
    assert ModelWithVanillaMoneyField.objects.filter(q).count() == 1
    assert ModelWithVanillaMoneyField.objects.filter(q).count() == 1


def test_nonempty_in_iterator(quotes):
    a, _ = quotes
    queryset = ModelWithVanillaMoneyField.objects.filter(money__in=iter([Money(10, "USD")]))
    assert list(queryset.values_list("pk", flat=True)) == [a.pk]


def test_empty_in_q_reuse_in_or(quotes):
    a, _ = quotes
    q = Q(money__in=[]) | Q(pk=a.pk)
    assert list(ModelWithVanillaMoneyField.objects.filter(q).values_list("pk", flat=True)) == [a.pk]
    assert list(ModelWithVanillaMoneyField.objects.filter(q).values_list("pk", flat=True)) == [a.pk]


@pytest.mark.parametrize(
    "make_query",
    (
        lambda empty: empty,
        lambda empty: empty & Q(integer=0),
        lambda empty: empty | Q(integer=0),
        lambda empty: ~empty,
        lambda empty: ~empty & Q(integer=0),
        lambda empty: empty | Q(integer=1),
        lambda empty: empty & Q(integer=1),
    ),
)
def test_empty_in_matches_native_in(quotes, make_query):
    native_result = set(
        ModelWithVanillaMoneyField.objects.filter(make_query(Q(integer__in=[]))).values_list("pk", flat=True)
    )
    money_result = set(
        ModelWithVanillaMoneyField.objects.filter(make_query(Q(money__in=[]))).values_list("pk", flat=True)
    )
    assert money_result == native_result


def test_empty_in_repeated_q_argument(quotes):
    a, _ = quotes
    q = Q(money__in=[])
    assert ModelWithVanillaMoneyField.objects.filter(q, q).count() == 0
    assert ModelWithVanillaMoneyField.objects.filter(q).count() == 0

    q = Q(money__in=[]) | Q(pk=a.pk)
    assert list(ModelWithVanillaMoneyField.objects.filter(q, q).values_list("pk", flat=True)) == [a.pk]
    assert list(ModelWithVanillaMoneyField.objects.filter(q).values_list("pk", flat=True)) == [a.pk]


def test_empty_in_repeated_generator(quotes):
    q = Q(money__in=(value for value in []))
    assert ModelWithVanillaMoneyField.objects.filter(q, q).count() == 0
    assert ModelWithVanillaMoneyField.objects.filter(q).count() == 0
