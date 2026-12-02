from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.test import TestCase

from django_tables2 import LazyPaginator, PaginationReceipt


class FakeQuerySet:
    objects = range(1, 10**6)

    def count(self):
        raise AssertionError("LazyPaginator should not call QuerySet.count()")

    def __getitem__(self, key):
        return self.objects[key]

    def __iter__(self):
        yield next(self.objects)


class LazyPaginatorTest(TestCase):
    def test_compare_to_default_paginator(self):
        objects = list(range(1, 1000))

        paginator = Paginator(objects, 10)
        lazy_paginator = LazyPaginator(objects, 10)
        self.assertEqual(paginator.page(1).object_list, lazy_paginator.page(1).object_list)
        self.assertEqual(paginator.page(10).object_list, lazy_paginator.page(10).object_list)
        self.assertEqual(paginator.page(100).object_list, lazy_paginator.page(100).object_list)

    def test_no_count_call(self):
        paginator = LazyPaginator(FakeQuerySet(), 10)
        # num_pages initially is None, but is page_number + 1 after requesting a page.
        self.assertEqual(paginator.num_pages, None)

        paginator.page(1)
        self.assertEqual(paginator.num_pages, 2)
        paginator.page(3)
        self.assertEqual(paginator.num_pages, 4)

        paginator.page(1.0)
        # and again decreases when a lower page nu
        self.assertEqual(paginator.num_pages, 2)

        with self.assertRaisesMessage(PageNotAnInteger, "That page number is not an integer"):
            paginator.page(1.5)

        with self.assertRaisesMessage(EmptyPage, "That page number is less than 1"):
            paginator.page(-1)

        with self.assertRaises(NotImplementedError):
            paginator.count()

        with self.assertRaises(NotImplementedError):
            paginator.page_range()

        # last page
        last_page_number = 10**5
        paginator.page(last_page_number)

        with self.assertRaisesMessage(EmptyPage, "That page contains no results"):
            paginator.page(last_page_number + 1)

    def test_lookahead(self):
        objects = list(range(1, 1000))
        paginator = LazyPaginator(objects, 10, look_ahead=3)

        self.assertEqual(paginator.look_ahead, 3)
        self.assertEqual(paginator.page(1).object_list, list(range(1, 11)))
        self.assertEqual(paginator.num_pages, 4)

        self.assertEqual(paginator.page(98).object_list, list(range(971, 981)))
        self.assertEqual(paginator.num_pages, 100)

    def test_number_is_none(self):
        """When number=None is supplied, the paginator should serve its first page."""
        objects = list(range(1, 1000))
        paginator = LazyPaginator(objects, 10, look_ahead=3)
        self.assertEqual(paginator.page(None).object_list, list(range(1, 11)))
        self.assertEqual(paginator.num_pages, 4)

        objects = list(range(1, 20))
        paginator = LazyPaginator(objects, 10, look_ahead=3)
        self.assertEqual(paginator.page(None).object_list, list(range(1, 11)))


class PaginationReceiptTest(TestCase):
    def test_probe_reports_lower_bound_not_final(self):
        """Probing a middle page yields a lower bound, not a confirmed last page."""
        paginator = LazyPaginator(list(range(1, 6)), 2)

        page, receipt = paginator.page_with_receipt(1)
        self.assertEqual(page.object_list, [1, 2])
        self.assertEqual(receipt.page_number, 1)
        self.assertEqual(receipt.lower_bound, 2)
        self.assertEqual(receipt.final_page, None)
        self.assertFalse(receipt.is_final)
        self.assertEqual(receipt.num_pages, 2)

    def test_reaching_last_page_confirms_final(self):
        """Reading the last page confirms the final page in the receipt."""
        paginator = LazyPaginator(list(range(1, 6)), 2)

        paginator.page(1)
        page, receipt = paginator.page_with_receipt(3)
        self.assertEqual(page.object_list, [5])
        self.assertTrue(receipt.is_final)
        self.assertEqual(receipt.final_page, 3)
        self.assertEqual(receipt.lower_bound, 3)
        self.assertEqual(receipt.num_pages, 3)

    def test_confirmed_final_is_not_downgraded_by_earlier_pages(self):
        """Re-reading an earlier page keeps the confirmed last page of the view."""
        paginator = LazyPaginator(list(range(1, 6)), 2)

        paginator.page(1)
        self.assertEqual(paginator.num_pages, 2)
        paginator.page(3)
        self.assertEqual(paginator.num_pages, 3)

        _, receipt = paginator.page_with_receipt(1)
        self.assertEqual(paginator.num_pages, 3)
        self.assertTrue(receipt.is_final)
        self.assertEqual(receipt.final_page, 3)

    def test_unconfirmed_estimate_may_still_downgrade(self):
        """Without a confirmed last page, estimates may decrease as before."""
        paginator = LazyPaginator(list(range(1, 6)), 2)

        paginator.page(2)
        self.assertEqual(paginator.num_pages, 3)
        paginator.page(1)
        self.assertEqual(paginator.num_pages, 2)
        self.assertFalse(paginator.receipt.is_final)

    def test_empty_page_beyond_end_records_nothing(self):
        """An empty fetch proves nothing about the pages before it."""
        paginator = LazyPaginator(list(range(1, 6)), 2)

        with self.assertRaisesMessage(EmptyPage, "That page contains no results"):
            paginator.page(10)
        receipt = paginator.receipt
        self.assertEqual(receipt.lower_bound, None)
        self.assertFalse(receipt.is_final)

    def test_orphan_tail_confirms_previous_full_page(self):
        """A tail fitting in `orphans` confirms the previous, full page as last."""
        paginator = LazyPaginator(list(range(1, 6)), 2, orphans=1)

        with self.assertRaisesMessage(EmptyPage, "That page contains no results"):
            paginator.page(3)
        receipt = paginator.receipt
        self.assertTrue(receipt.is_final)
        self.assertEqual(receipt.final_page, 2)
        self.assertEqual(paginator.num_pages, 2)

    def test_orphan_empty_fetch_records_nothing(self):
        """With orphans, a completely empty candidate page confirms nothing."""
        paginator = LazyPaginator(list(range(1, 5)), 2, orphans=1)

        with self.assertRaisesMessage(EmptyPage, "That page contains no results"):
            paginator.page(3)
        self.assertFalse(paginator.receipt.is_final)

    def test_views_are_independent(self):
        """Different data or pagination configuration form independent views."""
        old_objects = list(range(1, 6))
        old_view = LazyPaginator(old_objects, 2)
        old_view.page(3)
        self.assertTrue(old_view.receipt.is_final)

        # A refreshed list or a different page size starts out unknown again.
        for view in (LazyPaginator(list(range(1, 6)), 2), LazyPaginator(old_objects, 3)):
            self.assertFalse(view.receipt.is_final)
            self.assertNotEqual(view.version, old_view.version)

        # The confirmed range of the old view is unaffected by other views.
        LazyPaginator(list(range(1, 100)), 2).page(10)
        self.assertEqual(old_view.receipt.final_page, 3)

    def test_explicit_version(self):
        """Callers can tie a view to an externally defined data version."""
        objects = list(range(1, 6))
        self.assertEqual(
            LazyPaginator(objects, 2, version="v1").version,
            LazyPaginator(objects, 2, version="v1").version,
        )
        self.assertNotEqual(
            LazyPaginator(objects, 2, version="v1").version,
            LazyPaginator(objects, 2, version="v2").version,
        )

    def test_growing_data_releases_confirmation(self):
        """Observing more pages than the confirmed last page releases it."""
        objects = list(range(1, 6))
        paginator = LazyPaginator(objects, 2)
        paginator.page(3)
        self.assertTrue(paginator.receipt.is_final)

        objects.extend(range(6, 11))
        _, receipt = paginator.page_with_receipt(3)
        self.assertFalse(receipt.is_final)
        self.assertEqual(receipt.lower_bound, 4)

    def test_receipt_equality_and_repr(self):
        paginator = LazyPaginator(list(range(1, 6)), 2)
        _, receipt = paginator.page_with_receipt(1)

        self.assertEqual(receipt, paginator._receipt(page_number=1))
        self.assertNotEqual(receipt, paginator._receipt(page_number=2))
        self.assertNotEqual(receipt, object())
        self.assertEqual(repr(receipt), "<PaginationReceipt page=1 lower_bound=2>")

        paginator.page(3)
        self.assertEqual(repr(paginator.receipt), "<PaginationReceipt page=None final_page=3>")
