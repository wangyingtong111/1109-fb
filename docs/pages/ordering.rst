Alternative column ordering
===========================

When using QuerySet data, one might want to show a computed value which is not
in the database. In this case, attempting to order the column will cause an
exception::

    # models.py
    class Person(models.Model):
        first_name = models.CharField(max_length=200)
        family_name = models.CharField(max_length=200)

        @property
        def name(self):
            return f"{self.first_name} {self.family_name}"

    # tables.py
    class PersonTable(tables.Table):
        name = tables.Column()

::

    >>> table = PersonTable(Person.objects.all())
    >>> table.order_by = "name"
    >>>
    >>> # will result in:
    FieldError: Cannot resolve keyword 'name' into field. Choices are: first_name, family_name

To prevent this, django-tables2 allows two ways to specify custom ordering:
accessors and :meth:`~.order_FOO` methods.

.. _order-by-accessors:

Ordering by accessors
---------------------

You can supply an ``order_by`` argument containing a name or a tuple of the
names of the columns the database should use to sort it::

    class PersonTable(tables.Table):
        name = tables.Column(order_by=("first_name", "family_name"))

`~.Accessor` syntax can be used as well, as long as they point to a model field.

If ordering does not make sense for a particular column, it can be disabled via
the ``orderable`` argument::

    class SimpleTable(tables.Table):
        name = tables.Column()
        actions = tables.Column(orderable=False)


.. _table.order_foo:

:meth:`table.order_FOO` methods
--------------------------------

Another solution for alternative ordering is being able to chain functions on to
the original QuerySet. This method allows more complex functionality giving the
ability to use all of Django's QuerySet API.

Adding a `Table.order_FOO` method (where `FOO` is the name of the column),
gives you the ability to chain to, or modify, the original QuerySet when that
column is selected to be ordered.

The method takes two arguments: `QuerySet`, and `is_descending`. The return
must be a tuple of two elements. The first being the QuerySet and the second
being a boolean; note that modified QuerySet will only be used if the boolean is
`True`.

For example, let's say instead of ordering alphabetically, ordering by
amount of characters in the first_name is desired.
The implementation would look like this:
::

    # tables.py
    from django.db.models.functions import Length

    class PersonTable(tables.Table):
        name = tables.Column()

        def order_name(self, queryset, is_descending):
            queryset = queryset.annotate(
                length=Length("first_name")
            ).order_by(("-" if is_descending else "") + "length")
            return (queryset, True)



As another example, presume the situation calls for being able to order by a
mathematical expression. In this scenario, the table needs to be able to be
ordered by the sum of both the shirts and the pants. The custom column will
have its value rendered using :ref:`table.render_FOO`.

This can be achieved like this::

    # models.py
    class Person(models.Model):
        first_name = models.CharField(max_length=200)
        family_name = models.CharField(max_length=200)
        shirts = models.IntegerField()
        pants = models.IntegerField()


    # tables.py
    from django.db.models import F

    class PersonTable(tables.Table):
        clothing = tables.Column()

        class Meta:
            model = Person

        def render_clothing(self, record):
            return str(record.shirts + record.pants)

        def order_clothing(self, queryset, is_descending):
            queryset = queryset.annotate(
                amount=F("shirts") + F("pants")
            ).order_by(("-" if is_descending else "") + "amount")
            return (queryset, True)


Using :meth:`Column.order` on custom columns
--------------------------------------------

If you created a custom column, which also requires custom ordering like
explained above, you can add the body of your ``order_foo`` method to the
order method on your custom column, to allow easier reuse.

For example, the `PersonTable` from above could also be defined like this::

    class ClothingColumn(tables.Column):
        def render(self, record):
            return str(record.shirts + record.pants)

        def order(self, queryset, is_descending):
            queryset = queryset.annotate(
                amount=F("shirts") + F("pants")
            ).order_by(("-" if is_descending else "") + "amount")
            return (queryset, True)


    class PersonTable(tables.Table):
        clothing = ClothingColumn()

        class Meta:
            model = Person


.. _order-key:

Ordering that works for any data source
---------------------------------------

The ``order_FOO`` methods and ``order_by`` accessors above target the database
and only apply to queryset data. When the same table is sometimes fed by a
queryset and sometimes by an in-memory list (for example a review draft), the
two data sources must produce the exact same ordering and pagination.

Pass an ``order_key`` callable to a column to define the business value used to
sort it. The callable receives a single record and returns the value to order
by, or the ``tables.MISSING`` sentinel when the record has no value::

    import django_tables2 as tables


    def grade_key(record):
        grade = record.get("grade")
        # ``None`` means "not graded", while 0 is a perfectly valid grade.
        return tables.MISSING if grade is None else grade


    class DeclarationTable(tables.Table):
        ref = tables.Column()
        grade = tables.Column(order_key=grade_key)

The same callable is used for both queryset and list data. Queryset rows are
materialized and ordered in Python, so switching data sources cannot change the
resulting order or the members of a page.

Missing-value policy
^^^^^^^^^^^^^^^^^^^^^

Values returned as ``tables.MISSING`` are always ordered **last**, independent
of the ascending or descending direction of the column. Genuine values,
including ``0`` and empty strings, keep their natural order. With grades
``0``, ``7`` and ungraded rows this gives::

    ascending  -> 0, 7, ungraded
    descending -> 7, 0, ungraded

Use ``missing_values`` to treat an ordinary sentinel the same as a value that
is genuinely absent from the record. This is useful when the business data
uses a plain text marker such as ``"未知"`` rather than leaving the key out::

    class Table(tables.Table):
        state = tables.Column(
            order_key=lambda record: record.get("state", tables.MISSING),
            missing_values=("未知",),
        )

Both the explicit ``"未知"`` value and records without a ``state`` key are then
ordered last.

Multi-column ordering
^^^^^^^^^^^^^^^^^^^^^

``order_key`` columns can be combined with ordinary columns in one request.
Each column keeps its own direction, and records that compare equal keep their
original position, giving a stable ordering. Columns without an ``order_key``
keep using their declared accessors, whether they resolve to ORM fields or to
list keys. Repeated aliases for the same column in a request keep their first
occurrence, so a saved ordering always reproduces the same page.
