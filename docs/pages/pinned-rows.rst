.. _pinned_rows:

Pinned rows
===========

This feature allows one to pin certain rows to the top or bottom of your table.
Provide an implementation for one or two of these methods, returning an iterable
(QuerySet, list of dicts, list objects) representing the pinned data:

* `get_top_pinned_data(self)` - Displays the returned rows on top.
* `get_bottom_pinned_data(self)` - Displays the returned rows at the bottom.

Pinned rows are not affected by sorting and pagination, they will be present on every
page of the table, regardless of ordering.
Values will be rendered just like you are used to for normal rows.

Example::

    class Table(tables.Table):
        first_name = tables.Column()
        last_name = tables.Column()

        def get_top_pinned_data(self):
            return [
                {"first_name": "Janet", "last_name": "Crossen"},
                # key "last_name" is None here, so the default value will be rendered.
                {"first_name": "Trine", "last_name": None}
            ]

.. note:: If you need very different rendering for the bottom pinned rows, chances are
          you actually want to use column footers: :ref:`column-footers`

Pinned rows and pagination
~~~~~~~~~~~~~~~~~~~~~~~~~~

Pinned rows are presentation companions: they share the row rendering machinery
with regular records, but they do **not** participate in business pagination.
When you call `.Table.paginate`, the configured paginator counts and slices the
table's regular records only (the internal ``Table.business_rows`` container),
so ``table.paginator.count`` and ``table.paginator.num_pages`` always describe
the real records. The paginator's original rules are preserved, including
``per_page``, ``orphans`` (lonely tail items merged into the previous page) and
lower-bound paginators such as `.LazyPaginator`.

After pagination, ``table.page`` (and ``table.paginator.page(number)``) is a
role-explicit view assembled in the order in which rows are actually delivered:

1. all top pinned rows (for example an application/guide note shown on every page),
2. the regular rows of the effective page,
3. all bottom pinned rows (for example a closing/countersign note).

Each bound row carries a ``role`` attribute: ``"normal"``, ``"top_pinned"`` or
``"bottom_pinned"``. The page's ``object_list`` is a
:class:`~django_tables2.rows.PinnedPageRows` instance with
``top_pinned_rows``, ``regular_rows`` and ``bottom_pinned_rows`` sections.

For example, with regular records ``A, B, C``, ``per_page=2`` and one guide
row on top plus one remark row at the bottom::

    page 1 -> guide, A, B, remark      (paginator.count == 3, num_pages == 2)
    page 2 -> guide, C, remark

If the regular record set is empty, the business view reports
``count == 0`` and ``num_pages == 0`` and delivers no rows; the non-empty
pinned rows are not turned into a fabricated valid page. A paginator that only
knows a lower bound (`.LazyPaginator`) likewise never uses pinned rows to infer
the existence of a next page.

The flat full read is unchanged: ``table.rows`` (and rendering a table without
calling `.Table.paginate`) still iterates top pinned rows, all regular records
and bottom pinned rows in the previous order, and the pinned rows keep their
positions in slices of ``table.rows``.

Including or omitting pinned rows in a full read/export
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

`.Table.as_values` accepts ``include_pinned`` (default ``True``), so the
field-passthrough/export path can choose whether the fixed description rows are
part of a whole-table read. This choice is independent of the pagination count::

    list(table.as_values())                    # header + pinned + all regular rows
    list(table.as_values(include_pinned=False)) # header + regular records only

`.TableExport` accepts the same ``include_pinned`` argument, and
`.ExportMixin` exposes an ``export_include_pinned`` class attribute
(default ``True``). Setting it to ``False`` makes the read-only whole-table
export omit the description rows without changing the determined regular
record count.

.. _pinned_row_attributes:

Attributes for pinned rows
~~~~~~~~~~~~~~~~~~~~~~~~~~

You can override the attributes used to render the ``<tr>`` tag of the pinned rows using: ``pinned_row_attrs``.
This works exactly like :ref:`row-attributes`.

.. note:: By default the ``<tr>`` tags for pinned rows will get the attribute ``class="pinned-row"``.

    .. sourcecode:: django

        <tr class="odd pinned-row" ...> [...] </tr>
        <tr class="even pinned-row" ...> [...] </tr>
