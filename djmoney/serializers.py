import json
import sys

import django
from django.core.serializers.base import DeserializationError
from django.core.serializers.json import Serializer as JSONSerializer

from djmoney.money import Money

from .models.fields import MoneyField
from .utils import get_currency_field_name


Serializer = JSONSerializer


def _resolve_default_currency(default_currencies, model_label, field_name):
    """
    Look up the legacy default currency for ``field_name`` of ``model_label``.

    ``default_currencies`` may either map every money field name directly to a
    currency code or, to support different models sharing field names, map a model
    label to such a field mapping.
    """
    model_defaults = default_currencies.get(model_label)
    if isinstance(model_defaults, dict):
        if field_name not in model_defaults:
            raise DeserializationError(
                f"No legacy default currency is configured for field '{field_name}' of model '{model_label}'."
            )
        return model_defaults[field_name]
    if model_defaults is not None:
        return model_defaults
    if field_name not in default_currencies:
        raise DeserializationError(
            f"No legacy default currency is configured for field '{field_name}' of model '{model_label}'."
        )
    return default_currencies[field_name]


def _resolve_currency(
    currency_value, currency_present, model_label, pk, field_name, index, default_currencies
):
    """
    Resolve the currency of a money field while importing a snapshot.

    A currency explicitly stored in the snapshot always wins. An explicitly empty
    currency is rejected with the location of the offending record. When the
    currency column is missing entirely (old snapshots) the importer falls back to
    the provided legacy configuration instead of silently using a system default.
    """
    location = f"object #{index} (model '{model_label}', pk {pk}), field '{field_name}'"
    if currency_value is not None and currency_value != "":
        return currency_value
    if currency_present:
        raise DeserializationError(
            f"Currency is empty for {location}. Provide an explicit currency or a legacy default configuration."
        )
    if default_currencies is None:
        raise DeserializationError(f"Currency is missing for {location}.")
    return _resolve_default_currency(default_currencies, model_label, field_name)


def Deserializer(stream_or_string, **options):  # noqa
    """
    Deserialize a stream or string of JSON data.

    Legacy snapshots that predate the currency column can be imported by passing
    ``default_currencies``: a mapping of money field names (or model labels to such
    mappings) to the currency code that was used when the snapshot was exported.
    Current files keep the strict behaviour and must always carry an explicit,
    non-empty currency next to every non-null money value.
    """
    # Local imports to allow using modified versions of `_get_model` / `_get_model_from_node`
    # It could be patched in runtime via `unittest.mock.patch` for example
    from django.core.serializers.python import Deserializer as PythonDeserializer

    if django.VERSION < (5, 2):
        from django.core.serializers.python import _get_model
    else:
        _get_model = PythonDeserializer._get_model_from_node

    ignore = options.pop("ignorenonexistent", False)
    default_currencies = options.pop("default_currencies", None)

    if not isinstance(stream_or_string, (bytes, str)):
        stream_or_string = stream_or_string.read()
    if isinstance(stream_or_string, bytes):
        stream_or_string = stream_or_string.decode("utf-8")
    try:
        for index, obj in enumerate(json.loads(stream_or_string)):
            try:
                Model = _get_model(obj["model"])
            except DeserializationError:
                if ignore:
                    continue
                else:
                    raise
            money_fields = {}
            fields = {}
            field_names = {field.name for field in Model._meta.get_fields()}
            for field_name, field_value in obj["fields"].items():
                if ignore and field_name not in field_names:
                    # skip fields no longer on model
                    continue
                field = Model._meta.get_field(field_name)
                if isinstance(field, MoneyField) and field_value is not None:
                    currency_field_name = get_currency_field_name(field_name, field)
                    currency_present = currency_field_name in obj["fields"]
                    currency_value = obj["fields"].get(currency_field_name)
                    currency = _resolve_currency(
                        currency_value,
                        currency_present,
                        obj["model"],
                        obj.get("pk"),
                        field_name,
                        index,
                        default_currencies,
                    )
                    money_fields[field_name] = Money(field_value, currency)
                else:
                    fields[field_name] = field_value
            obj["fields"] = fields

            for inner_obj in PythonDeserializer([obj], **options):
                for field, value in money_fields.items():
                    setattr(inner_obj.object, field, value)
                yield inner_obj
    except (GeneratorExit, DeserializationError):
        raise
    except Exception as exc:
        raise DeserializationError.with_traceback(DeserializationError(exc), sys.exc_info()[2])
