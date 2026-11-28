import json
from unittest.mock import patch

import django
from django.core.management import call_command
from django.core.serializers.base import DeserializationError

import pytest

from djmoney.money import Money
from djmoney.serializers import Deserializer, Serializer

from .testapp.models import (
    ModelWithDefaultAsInt,
    ModelWithNullableCurrency,
    ModelWithSharedCurrency,
    SimpleModel,
)


pytestmark = pytest.mark.django_db


def test_m2m_fields_are_not_lost(concrete_instance, m2m_object):
    """
    See #184.
    """
    value = Serializer().serialize([concrete_instance])
    m2m_data = list(Deserializer(value, ignorenonexistent=True))[0].m2m_data
    assert m2m_object in ModelWithDefaultAsInt.objects.filter(pk__in=m2m_data["m2m_field"])


@pytest.fixture
def fixture_file(tmpdir):
    return tmpdir.join("dump.json")


def dumpdata(capsys):
    call_command("dumpdata", "testapp")
    return capsys.readouterr()[0]


def loaddata(fixture_file, ignore_value=False):
    call_command("loaddata", str(fixture_file), ignorenonexistent=ignore_value)


def test_dumpdata(capsys, fixture_file):
    money = Money(10, "EUR")
    instance = ModelWithDefaultAsInt.objects.create(money=money)
    data = dumpdata(capsys)
    fixture_file.write(data)
    instance.delete()
    loaddata(fixture_file)
    assert ModelWithDefaultAsInt.objects.get().money == money


def test_load_invalid(fixture_file):
    data = '[{"model": "testapp.unknown_model", "pk": 1, "fields": {"money_currency": "USD", "money": "1.00"}}]'
    fixture_file.write(data)
    with pytest.raises(DeserializationError):
        loaddata(fixture_file)


def test_load_invalid_ignore(fixture_file):
    data = (
        '[{"model": "testapp.unknown_model", "pk": 1, "fields": {"money_currency": "USD", "money": "1.00"}}, '
        '{"model": "testapp.modelwithdefaultasint", "pk": 2, "fields": {"money_currency": "USD", "money": "1.00"}}]'
    )
    fixture_file.write(data)
    loaddata(fixture_file, True)


def test_old_fields_skip(capsys, fixture_file):
    money = Money(10, "EUR")
    instance = ModelWithDefaultAsInt.objects.create(money=money)
    data = dumpdata(capsys)
    instance.delete()
    out = json.loads(data)
    out[0]["fields"]["old_field"] = 1
    out = json.dumps(out)
    fixture_file.write(out)
    loaddata(fixture_file, True)
    assert ModelWithDefaultAsInt.objects.get().money == money


def test_deserialization_error():
    with pytest.raises(DeserializationError):
        list(Deserializer("invalid JSON"))


@pytest.mark.skipif(django.VERSION >= (5, 2), reason="_get_model was removed in Django 5.2")
def test_patched_get_model(fixture_file):
    """Sometimes it is useful to patch `django.code.serializers.python._get_model`.

    Our code should use the patched version."""
    data = '[{"model": "testapp.unknown_model", "pk": 1, "fields": {"money_currency": "USD", "money": "1.00"}}]'
    fixture_file.write(data)

    def _get_model(identifier):
        return ModelWithDefaultAsInt

    with patch("django.core.serializers.python._get_model", _get_model):
        loaddata(fixture_file)
    assert ModelWithDefaultAsInt.objects.get().money == Money(1, "USD")


@pytest.mark.skipif(django.VERSION < (5, 2), reason="Deserializer API were added in Django 5.2")
def test_patched_get_model_from_node(fixture_file):
    """Sometimes it is useful to patch `django.code.serializers.python.Deserializer._get_model_from_node`.

    Our code should use the patched version."""
    data = '[{"model": "testapp.unknown_model", "pk": 1, "fields": {"money_currency": "USD", "money": "1.00"}}]'
    fixture_file.write(data)

    def _get_model_from_node(self, identifier):
        return ModelWithDefaultAsInt

    with patch("django.core.serializers.python.Deserializer._get_model_from_node", _get_model_from_node):
        loaddata(fixture_file)
    assert ModelWithDefaultAsInt.objects.get().money == Money(1, "USD")


def test_serialize_currency_field(fixture_file):
    data = """[
    {
        "model": "testapp.modelwithsharedcurrency",
        "pk": 1,
        "fields": {"first": "1.00", "second": "2.00", "currency": "USD"}
    }
]"""
    fixture_file.write(data)
    loaddata(fixture_file)
    assert ModelWithSharedCurrency.objects.get().first == Money(1, "USD")


V1_SNAPSHOT = """[
    {"model": "testapp.simplemodel", "pk": 1, "fields": {"money": "3.50"}},
    {"model": "testapp.simplemodel", "pk": 2, "fields": {"money": "7.25", "money_currency": "USD"}},
    {"model": "testapp.simplemodel", "pk": 3, "fields": {"money": "9.00", "money_currency": ""}}
]"""

LEGACY_SNAPSHOT = """[
    {"model": "testapp.simplemodel", "pk": 1, "fields": {"money": "3.50"}},
    {"model": "testapp.simplemodel", "pk": 2, "fields": {"money": "7.25", "money_currency": "USD"}}
]"""

NULL_AMOUNT_SNAPSHOT = (
    '[{"model": "testapp.modelwithnullablecurrency", "pk": 4, "fields": {"money": null}}]'
)


def test_legacy_default_currency_restores_missing_currency():
    objects = list(Deserializer(LEGACY_SNAPSHOT, default_currencies={"money": "CAD"}))
    assert objects[0].object.money == Money("3.50", "CAD")


def test_legacy_default_currency_keeps_explicit_currency():
    objects = list(Deserializer(LEGACY_SNAPSHOT, default_currencies={"money": "CAD"}))
    assert objects[1].object.money == Money("7.25", "USD")


def test_legacy_default_currency_by_model_label():
    objects = list(
        Deserializer(LEGACY_SNAPSHOT, default_currencies={"testapp.simplemodel": {"money": "CAD"}})
    )
    assert objects[0].object.money == Money("3.50", "CAD")


def test_explicit_empty_currency_reports_its_location():
    with pytest.raises(DeserializationError) as exc_info:
        list(Deserializer(V1_SNAPSHOT, default_currencies={"money": "CAD"}))
    message = str(exc_info.value)
    assert "pk 3" in message
    assert "money" in message
    assert "testapp.simplemodel" in message


def test_explicit_null_currency_reports_its_location():
    data = (
        '[{"model": "testapp.simplemodel", "pk": 5, '
        '"fields": {"money": "1.00", "money_currency": null}}]'
    )
    with pytest.raises(DeserializationError) as exc_info:
        list(Deserializer(data, default_currencies={"money": "CAD"}))
    message = str(exc_info.value)
    assert "Currency is empty" in message
    assert "pk 5" in message


def test_missing_currency_without_legacy_config_is_strict():
    with pytest.raises(DeserializationError) as exc_info:
        list(Deserializer(V1_SNAPSHOT))
    message = str(exc_info.value)
    assert "pk 1" in message
    assert "money" in message


def test_missing_legacy_config_does_not_fall_back_to_system_currency():
    with pytest.raises(DeserializationError):
        list(
            Deserializer(
                LEGACY_SNAPSHOT,
                default_currencies={"testapp.simplemodel": {"other_money": "CAD"}},
            )
        )


def test_null_amount_is_restored_without_currency():
    objects = list(Deserializer(NULL_AMOUNT_SNAPSHOT, default_currencies={"money": "CAD"}))
    assert objects[0].object.money is None


def test_legacy_snapshot_roundtrip_to_database():
    for deserialized_object in Deserializer(LEGACY_SNAPSHOT, default_currencies={"money": "CAD"}):
        deserialized_object.save()
    assert SimpleModel.objects.get(pk=1).money == Money("3.50", "CAD")
    assert SimpleModel.objects.get(pk=2).money == Money("7.25", "USD")


def test_null_amount_roundtrip_to_database():
    snapshot = '[{"model": "testapp.modelwithnullablecurrency", "pk": 1, "fields": {"money": null}}]'
    for deserialized_object in Deserializer(snapshot, default_currencies={"money": "CAD"}):
        deserialized_object.save()
    assert ModelWithNullableCurrency.objects.get(pk=1).money is None


def test_legacy_default_currency_for_shared_currency_field():
    data = (
        '[{"model": "testapp.modelwithsharedcurrency", "pk": 1, '
        '"fields": {"first": "1.00", "second": "2.00"}}]'
    )
    objects = list(Deserializer(data, default_currencies={"first": "EUR", "second": "EUR"}))
    instance = objects[0].object
    assert instance.first == Money(1, "EUR")
    assert instance.second == Money(2, "EUR")
