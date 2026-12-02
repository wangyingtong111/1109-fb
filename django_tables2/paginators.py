from django.core.paginator import EmptyPage, Page, PageNotAnInteger, Paginator
from django.utils.translation import gettext as _


class PaginationReceipt:
    """
    Immutable receipt describing what a `.LazyPaginator` has established so far.

    A receipt is issued for a single pagination *view*: the combination of the
    underlying object list (the data version) and the pagination configuration
    (`per_page`, `orphans`, `look_ahead`). Receipts from different views are
    not comparable, `version` identifies the view a receipt belongs to.

    Attributes:

    - `version`: token identifying the pagination view.
    - `page_number`: the page this receipt was issued for, `None` for a receipt
      describing the paginator state not tied to a specific page request.
    - `lower_bound`: number of pages known to exist. This is an estimate which
      may grow as more pages are probed, unless the last page was verified.
    - `final_page`: the verified last page, or `None` if the end of the object
      list has not been reached yet.

    Use `is_final` to distinguish a verified last page from a mere lower bound,
    without ever running a full count query.

    .. versionadded :: 3.1.0
    """

    def __init__(self, version, page_number, lower_bound, final_page):
        self.version = version
        self.page_number = page_number
        self.lower_bound = lower_bound
        self.final_page = final_page

    @property
    def is_final(self):
        """Whether `final_page` was verified by actually reading the last page."""
        return self.final_page is not None

    @property
    def num_pages(self):
        """Best known number of pages: the verified last page if final, else the lower bound."""
        return self.final_page if self.is_final else self.lower_bound

    def __eq__(self, other):
        if not isinstance(other, PaginationReceipt):
            return NotImplemented
        return (
            self.version == other.version
            and self.page_number == other.page_number
            and self.lower_bound == other.lower_bound
            and self.final_page == other.final_page
        )

    def __repr__(self):
        if self.is_final:
            bounds = f"final_page={self.final_page}"
        else:
            bounds = f"lower_bound={self.lower_bound}"
        return f"<PaginationReceipt page={self.page_number} {bounds}>"


class LazyPaginator(Paginator):
    """
    Implement lazy pagination, preventing any count() queries.

    By default, for any valid page, the total number of pages for the paginator will be

     - `current + 1` if the number of records fetched for the current page offset is
       bigger than the number of records per page.
     - `current` if the number of records fetched is less than the number of records per page.

    The number of additional records fetched can be adjusted using `look_ahead`, which
    defaults to 1 page. If you like to provide a little more extra information on how much
    pages follow the current page, you can use a higher value.

    .. note::

        The number of records fetched for each page is `per_page * look_ahead + 1`, so increasing
        the value for `look_ahead` makes the view a bit more expensive.

    So::

        paginator = LazyPaginator(range(10000), 10)

        >>> paginator.page(1).object_list
        [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        >>> paginator.num_pages
        2
        >>> paginator.page(10).object_list
        [91, 92, 93, 94, 95, 96, 97, 98, 99, 100]
        >>> paginator.num_pages
        11
        >>> paginator.page(1000).object_list
        [9991, 9992, 9993, 9994, 9995, 9996, 9997, 9998, 9999]
        >>> paginator.num_pages
        1000

    Usage with `~.SingleTableView`::

        class UserListView(SingleTableView):
            table_class = UserTable
            table_data = User.objects.all()
            pagination_class = LazyPaginator

    Or with `~.RequestConfig`::

        RequestConfig(paginate={"paginator_class": LazyPaginator}).configure(table)

    For batch consumers, `~.LazyPaginator.page_with_receipt` additionally
    returns a `.PaginationReceipt`, stating whether the reported number of
    pages is a lower bound or an actually verified last page. Once the last
    page of a view is confirmed, probing earlier pages will not downgrade the
    confirmed range. The confirmation is tied to the pagination `version`: a
    new object list or a different pagination configuration forms an
    independent view which starts out unknown again.

    .. versionadded :: 2.0.0
    """

    look_ahead = 1

    def __init__(self, object_list, per_page, look_ahead=None, version=None, **kwargs):
        self._num_pages = None
        self._final_num_pages = None
        self._version = version
        if look_ahead is not None:
            self.look_ahead = look_ahead

        super().__init__(object_list, per_page, **kwargs)

    @property
    def version(self):
        """
        Token identifying this pagination view.

        Defaults to a token derived from the object list and the pagination
        configuration, so a refreshed object list, a different `per_page`,
        `orphans` or `look_ahead` forms an independent view. Pass `version` to
        the constructor to tie the view to an externally defined data version,
        for example a hash of the applied filters.
        """
        if self._version is not None:
            return self._version
        return (id(self.object_list), self.per_page, self.orphans, self.look_ahead)

    def validate_number(self, number):
        """Validate the given 1-based page number."""
        try:
            if isinstance(number, float) and not number.is_integer():
                raise ValueError
            number = int(number)
        except (TypeError, ValueError):
            raise PageNotAnInteger(_("That page number is not an integer"))
        if number < 1:
            raise EmptyPage(_("That page number is less than 1"))
        return number

    def page(self, number):
        # Number might be None, because the total number of pages is not known in this paginator.
        # If an unknown page is requested, serve the first page.
        number = self.validate_number(number or 1)
        bottom = (number - 1) * self.per_page
        top = bottom + self.per_page
        # Retrieve more objects to check if there is a next page.
        look_ahead_items = (self.look_ahead - 1) * self.per_page + 1
        objects = list(self.object_list[bottom : top + self.orphans + look_ahead_items])
        objects_count = len(objects)
        if objects_count > (self.per_page + self.orphans):
            # If another page is found, increase the estimated number of pages.
            estimate = number + (objects_count // self.per_page)
            if self._final_num_pages is not None:
                if estimate > self._final_num_pages:
                    # The observed data contradicts the previously confirmed
                    # last page, release the confirmation.
                    self._final_num_pages = None
                else:
                    # A confirmed last page is never downgraded by probing an
                    # earlier range of the same view.
                    estimate = max(estimate, self._final_num_pages)
            self._num_pages = estimate
            # In any case,  return only objects for this page.
            objects = objects[: self.per_page]
        elif (number != 1) and (objects_count <= self.orphans):
            if objects_count > 0:
                # The remaining rows fit in the `orphans` allowance of the
                # previous page, which must be a full page, so it is confirmed
                # to be the last one. A completely empty fetch proves nothing
                # about the pages before it, so no bounds are recorded then.
                self._num_pages = number - 1
                self._final_num_pages = number - 1
            raise EmptyPage(_("That page contains no results"))
        else:
            # This is the last page.
            self._num_pages = number
            # For rendering purposes in `table_page_range`, we have to remember the final count
            self._final_num_pages = number
        return Page(objects, number, self)

    def is_last_page(self, number):
        return number == self._final_num_pages

    def page_with_receipt(self, number):
        """
        Return the requested page along with a `.PaginationReceipt`.

        The receipt states whether the currently known number of pages is a
        lower bound or a verified last page, allowing batch consumers to
        persist confirmed bounds without running a count query.
        """
        page = self.page(number)
        return page, self._receipt(page.number)

    def _receipt(self, page_number=None):
        return PaginationReceipt(
            version=self.version,
            page_number=page_number,
            lower_bound=self._num_pages,
            final_page=self._final_num_pages,
        )

    @property
    def receipt(self):
        """`.PaginationReceipt` for the current state of this pagination view."""
        return self._receipt()

    def _get_count(self):
        raise NotImplementedError

    count = property(_get_count)

    def _get_num_pages(self):
        return self._num_pages

    num_pages = property(_get_num_pages)

    def _get_page_range(self):
        raise NotImplementedError

    page_range = property(_get_page_range)
