.. _pagination:

Pagination
==========

Pagination is easy, just call :meth:`.Table.paginate` and pass in the current
page number::

    def people_listing(request):
        table = PeopleTable(Person.objects.all())
        table.paginate(page=request.GET.get("page", 1), per_page=25)
        return render(request, "people_listing.html", {"table": table})

If you are using `.RequestConfig`, pass pagination options to the constructor::

    def people_listing(request):
        table = PeopleTable(Person.objects.all())
        RequestConfig(request, paginate={"per_page": 25}).configure(table)
        return render(request, "people_listing.html", {"table": table})

If you are using `SingleTableView`, the table will get paginated by default::

    class PeopleListView(SingleTableView):
        table_class = PeopleTable

You can control the max number of page buttons rendered with `DJANGO_TABLES2_PAGE_RANGE` 
in your settings.py::

    DJANGO_TABLES2_PAGE_RANGE = 10

The default value of 10, in a table with 101 pages, would render 
`1, 2, 3, 4, 5, 6, 7, 8, ..., 101` on page 1 of the table for example.

Disabling pagination
~~~~~~~~~~~~~~~~~~~~

If you are using `SingleTableView` and want to disable the default behavior,
set `SingleTableView.table_pagination = False`

Lazy pagination
~~~~~~~~~~~~~~~

The default `~django.core.paginators.Paginator` wants to count the number of items,
which might be an expensive operation for large QuerySets.
In those cases, you can use `.LazyPaginator`, which does not perform a count,
but also does not know what the total amount of pages will be, until you've hit
the last page.

The `.LazyPaginator` does this by fetching `n + 1` records where the number of records
per page is `n`. If it receives `n` or less records, it knows it is on the last page,
preventing rendering of the 'next' button and further "..." ellipsis.
Usage with `SingleTableView`::

    class UserListView(SingleTableView):
        table_class = UserTable
        table_data = User.objects.all()
        paginator_class = LazyPaginator

Batch receipts
~~~~~~~~~~~~~~

Batch consumers reading a list page by page often cannot afford a count query
per page either, but still need to know how much of the range is actually
known. `~.LazyPaginator.page_with_receipt` returns the requested page along
with a `~.PaginationReceipt` describing the current state of the pagination
*view*::

    paginator = LazyPaginator(objects, 2)

    page, receipt = paginator.page_with_receipt(1)
    receipt.lower_bound  # 2: at least two pages, more might follow
    receipt.is_final     # False: the end has not been reached yet

    page, receipt = paginator.page_with_receipt(3)
    receipt.is_final     # True: the last page was actually read
    receipt.final_page   # 3

The receipt distinguishes a lower bound (only probed, might grow) from a
verified last page. Once the last page of a view is confirmed, probing earlier
pages of the same view no longer downgrades the reported number of pages, so
the confirmed bounds can be persisted by the caller. A page without records
raises `~django.core.paginator.EmptyPage` instead of returning an empty fake
list; such a probe records nothing, because it proves nothing about the pages
before it. If `orphans` is configured, a tail of rows fitting in the orphan
allowance confirms the previous (necessarily full) page as the last one.

Each paginator instance is an independent view, identified by its
`~.LazyPaginator.version`. Refreshing the object list, changing `per_page` or
updating the filters producing the list forms a new view which starts out
unknown again, so confirmed bounds are never reused across data versions or
pagination configurations. Pass ``version`` to the constructor to tie the view
to an externally defined data version, for example a hash of the applied
filters::

    paginator = LazyPaginator(objects, 25, version=f"objects-{filter_hash}")
