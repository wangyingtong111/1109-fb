from django.core.exceptions import FieldDoesNotExist
from django.db.models import Case, F, Value, When
from django.db.models.constants import LOOKUP_SEP

from djmoney.money import Money

from ..utils import MONEY_CLASSES, get_currency_field_name
from .fields import MoneyField


class MoneyCase:
    """
    A segmented ``Money`` rule for a single :meth:`QuerySet.update` call.

    Both the amount and the currency columns of a :class:`~djmoney.models.fields.MoneyField`
    are driven by the very same list of :class:`~django.db.models.When` rules and the same
    default branch, so they can never get out of sync. Each rule must provide an explicit
    currency source: either a :class:`~djmoney.money.Money` value or an ``F()`` expression
    pointing at another money field.

    Example::

        Model.objects.update(
            money=MoneyCase(
                When(integer=0, then=Money(6, "EUR")),
                When(integer=1, then=F("second_money")),
                default=Money(0, "USD"),
            )
        )
    """

    def __init__(self, *whens, default=NotImplemented):
        self.whens = self._validate_whens(whens)
        self.default = default

    @staticmethod
    def _validate_whens(whens):
        for when in whens:
            if not isinstance(when, When):
                raise TypeError("MoneyCase expects django.db.models.When() rules as positional arguments.")
        if not whens:
            raise ValueError("MoneyCase requires at least one When() rule.")
        return list(whens)

    def build_cases(self, model, field_name):
        """
        Builds the parallel amount/currency ``Case`` expressions for ``field_name``.

        The returned keyword arguments are handed straight to Django's ``update()``;
        every ``F()`` and ``Value()`` is resolved by the ORM in the usual way.
        """
        field = self._get_money_field(model, field_name)
        amount_whens = []
        currency_whens = []
        for when in self.whens:
            amount_result, currency_result = self._build_result(model, when.result)
            amount_whens.append(When(when.condition, then=amount_result))
            currency_whens.append(When(when.condition, then=currency_result))

        amount_default, currency_default = self._build_default(model, field, field_name)
        amount_case = Case(*amount_whens, default=amount_default, output_field=field)
        currency_case = Case(*currency_whens, default=currency_default, output_field=self._currency_field(field))
        return {
            field_name: amount_case,
            get_currency_field_name(field_name, field): currency_case,
        }

    def _build_default(self, model, field, field_name):
        if self.default is NotImplemented:
            # Rows matched by no rule keep the values already stored in the table.
            return F(field_name), F(get_currency_field_name(field_name, field))
        return self._resolve_value(model, self.default, "default")

    def _build_result(self, model, result):
        return self._resolve_value(model, result, "rule")

    def _resolve_value(self, model, value, branch):
        if isinstance(value, Value):
            return self._resolve_value(model, value.value, branch)
        if isinstance(value, MONEY_CLASSES):
            return Value(value.amount), Value(str(value.currency))
        if isinstance(value, F):
            target_field = self._get_money_field(model, value.name)
            return (
                F(value.name),
                F(self._currency_path(value.name, target_field)),
            )
        raise ValueError(
            f"Every MoneyCase {branch} needs an explicit currency: pass a Money instance or an F() expression "
            f"pointing at a money field, got {value!r}."
        )

    @staticmethod
    def _get_money_field(model, name):
        opts = model._meta
        field = None
        for part in name.split(LOOKUP_SEP):
            try:
                field = opts.get_field(part)
            except FieldDoesNotExist as exc:
                raise ValueError(f"{name!r} does not point at a money field of {model.__name__}.") from exc
            if hasattr(field, "get_path_info"):
                opts = field.get_path_info()[-1].to_opts
        if not isinstance(field, MoneyField):
            raise ValueError(f"{name!r} is not a money field of {model.__name__}.")
        return field

    @staticmethod
    def _currency_field(field):
        return field._currency_field

    @staticmethod
    def _currency_path(name, target_field):
        parts = name.split(LOOKUP_SEP)
        parts[-1] = get_currency_field_name(parts[-1], target_field)
        return LOOKUP_SEP.join(parts)
