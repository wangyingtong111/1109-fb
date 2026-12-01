.. _WdInsertRowSpan:

``WD_INSERT_ROW_SPAN``
======================

Specifies how a row inserted within a vertically-merged cell relates to that
merge.

Example::

    from docx.enum.table import WD_INSERT_ROW_SPAN

    table.rows.insert_row(1, span=WD_INSERT_ROW_SPAN.SPLIT)

----

JOIN
    The inserted row joins the surrounding vertical span. A cell in the new row
    that falls inside an existing span becomes a continuation of that span, so
    the single merged cell grows to cover the new row.

SPLIT
    The inserted row breaks the surrounding vertical span at that point. The
    original cell keeps its content and its rows above the insertion; the rows
    below are rebuilt as a separate span beginning on the new row. Only the
    selected region is rebuilt, cells outside it are left untouched.
