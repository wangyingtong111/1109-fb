Usage
=====

Segmented money updates
-----------------------

``MoneyCase`` updates both the amount and the currency columns of a
:class:`~djmoney.models.fields.MoneyField` in a single
:meth:`~django.db.models.QuerySet.update` call. The two columns are driven by the
same :class:`~django.db.models.When` rules and the same default branch, so they can
never get out of sync.

A branch may either set a fixed :class:`~djmoney.money.Money` value, or copy another
money field through an :class:`~django.db.models.F` expression (its currency column is
resolved through the ORM as well). Rows that match no rule keep the values already
stored in the table when no ``default`` is provided::

    from django.db.models import F, When

    from djmoney.models.expressions import MoneyCase
    from djmoney.money import Money

    Model.objects.update(
        money=MoneyCase(
            When(group="A", then=Money(6, "EUR")),
            When(group="B", then=F("second_money")),
            default=Money(0, "USD"),
        )
    )

The first matching rule wins, and the same rule selects both the amount and the
currency for the row. Every branch (including ``default``) needs an explicit currency
source; a numeric branch without a currency raises ``ValueError`` before any SQL is
executed, so no row is partially updated.

Amount-only expressions such as ``F("money") * 2`` keep their existing behavior and
leave the currency column untouched.
