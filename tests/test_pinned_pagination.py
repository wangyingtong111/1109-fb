from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.test import SimpleTestCase

import django_tables2 as tables
from django_tables2.rows import BoundPinnedRow, PinnedPageRows, RowRole

from .utils import build_request, parse


class PinnedReviewTable(tables.Table):
    code = tables.Column()

    def get_top_pinned_data(self):
        return [{"code": "guide"}] if self.with_pins else []

    def get_bottom_pinned_data(self):
        return [{"code": "remark"}] if self.with_pins else []


def make_table(records, with_pins):
    table_class = type("ConfiguredPinnedTable", (PinnedReviewTable,), {"with_pins": with_pins})
    return table_class(records)


def page_codes(page):
    return [row.record["code"] for row in page]


class PinnedPaginationContractTest(SimpleTestCase):
    """
    The acceptance contract for role-separated pinned rows:

    - business counts and page existence come from the regular records and the
      configured paginator's original rules;
    - pinned description rows are delivered in actual effective page order;
    - the flat full read still optionally contains the fixed rows.
    """

    def _counts(self, with_pins, scenario):
        """Replay the three probe scenarios (1: two pages, 2: empty, 3: orphan)."""
        records = [] if with_pins and scenario == 2 else [{"code": value} for value in "ABC"]
        table = make_table(records, with_pins)
        orphans = 1 if scenario == 3 else 0
        table.paginate(per_page=2, orphans=orphans)
        return [table.paginator.count, table.paginator.num_pages, page_codes(table.page)]

    def test_main_view_without_pinned_rows_is_unchanged(self):
        self.assertEqual(self._counts(False, 1), [3, 2, ["A", "B"]])
        self.assertEqual(self._counts(False, 2), [3, 2, ["A", "B"]])
        self.assertEqual(self._counts(False, 3), [3, 1, ["A", "B", "C"]])

    def test_first_page_two_per_page(self):
        # A, B, C with 2 per page: page 1 carries guide/A/B/remark and the
        # business total only counts the three regular records.
        self.assertEqual(self._counts(True, 1), [3, 2, ["guide", "A", "B", "remark"]])

    def test_empty_business_set_is_explicit_empty_status(self):
        # Fixed rows are non-empty but must not fabricate a valid page when
        # there are no regular records.
        self.assertEqual(self._counts(True, 2), [0, 0, []])

    def test_orphan_tail_kept_by_paginator_rule(self):
        # orphans=1 merges the lone tail record C into the first effective page.
        self.assertEqual(self._counts(True, 3), [3, 1, ["guide", "A", "B", "C", "remark"]])

    def test_second_page_delivers_pinned_rows_in_order(self):
        table = make_table([{"code": value} for value in "ABC"], with_pins=True)
        table.paginate(per_page=2)

        self.assertEqual(table.paginator.count, 3)
        self.assertEqual(table.paginator.num_pages, 2)
        self.assertEqual(page_codes(table.paginator.page(1)), ["guide", "A", "B", "remark"])
        self.assertEqual(page_codes(table.paginator.page(2)), ["guide", "C", "remark"])

        table.page = table.paginator.page(2)
        self.assertEqual(page_codes(table.page), ["guide", "C", "remark"])

    def test_page_rows_have_explicit_roles(self):
        table = make_table([{"code": value} for value in "ABC"], with_pins=True)
        table.paginate(per_page=2)
        view = table.page.object_list
        self.assertIsInstance(view, PinnedPageRows)

        self.assertEqual([row.record["code"] for row in view.top_pinned_rows], ["guide"])
        self.assertEqual([row.record["code"] for row in view.regular_rows], ["A", "B"])
        self.assertEqual([row.record["code"] for row in view.bottom_pinned_rows], ["remark"])

        page_rows = list(table.page)

        self.assertEqual(
            [row.role for row in page_rows],
            [
                RowRole.TOP_PINNED,
                RowRole.NORMAL,
                RowRole.NORMAL,
                RowRole.BOTTOM_PINNED,
            ],
        )
        self.assertIsInstance(page_rows[0], BoundPinnedRow)
        self.assertIsInstance(page_rows[-1], BoundPinnedRow)
        self.assertEqual(page_rows[0].record["code"], "guide")
        self.assertEqual(page_rows[-1].record["code"], "remark")

    def test_flat_full_read_still_contains_fixed_rows(self):
        table = make_table([{"code": value} for value in "ABC"], with_pins=True)

        # Default/unpaginated view keeps the previous flat form with fixed rows.
        self.assertEqual(len(table.rows), 5)
        self.assertEqual(
            [row.record["code"] for row in table.rows],
            ["guide", "A", "B", "C", "remark"],
        )

        # Slicing the flat rows still re-attaches the fixed rows around the
        # requested regular slice (existing BoundRows behavior).
        self.assertEqual(
            [row.record["code"] for row in table.rows[0:2]],
            ["guide", "A", "B", "remark"],
        )

    def test_as_values_can_omit_or_keep_description_rows(self):
        table = make_table([{"code": value} for value in "ABC"], with_pins=True)

        with_pinned = list(table.as_values())
        self.assertEqual(with_pinned[0], ["Code"])
        self.assertEqual([row[0] for row in with_pinned[1:]], ["guide", "A", "B", "C", "remark"])

        without_pinned = list(table.as_values(include_pinned=False))
        self.assertEqual(without_pinned, [["Code"], ["A"], ["B"], ["C"]])

        # The export choice is independent of the business pagination count.
        table.paginate(per_page=2)
        self.assertEqual(table.paginator.count, 3)
        self.assertEqual(
            [row[0] for row in list(table.as_values(include_pinned=False))[1:]],
            ["A", "B", "C"],
        )

    def test_csv_export_can_choose_pinned_rows(self):
        from django_tables2.export.export import TableExport

        table = make_table([{"code": value} for value in "ABC"], with_pins=True)
        export_with = TableExport("csv", table)
        export_without = TableExport("csv", table, include_pinned=False)

        self.assertIn("guide", export_with.export())
        self.assertIn("remark", export_with.export())
        self.assertNotIn("guide", export_without.export())
        self.assertNotIn("remark", export_without.export())
        self.assertEqual(export_without.export().strip().splitlines(), ["Code", "A", "B", "C"])

    def test_pagination_exceptions_keep_original_messages(self):
        table = make_table([{"code": f"record-{index}"} for index in range(100)], with_pins=True)

        with self.assertRaisesMessage(EmptyPage, "That page contains no results"):
            table.paginate(Paginator, page=9999, per_page=10)

        with self.assertRaisesMessage(PageNotAnInteger, "That page number is not an integer"):
            table.paginate(Paginator, page="abc", per_page=10)

    def test_request_config_bad_page_on_empty_business_set(self):
        from django_tables2 import RequestConfig

        table = make_table([], with_pins=True)
        RequestConfig(build_request("/?page=5")).configure(table)

        self.assertEqual(table.paginator.count, 0)
        self.assertEqual(table.paginator.num_pages, 0)
        self.assertEqual(list(table.page), [])

    def test_cursor_independent_of_pinned_content(self):
        first = make_table([{"code": value} for value in "ABC"], with_pins=True)
        first.paginate(per_page=2)

        class ChangedGuideTable(PinnedReviewTable):
            with_pins = True

            def get_top_pinned_data(self):
                return [{"code": "changed-guide-content"}]

        second = ChangedGuideTable([{"code": value} for value in "ABC"])
        second.paginate(per_page=2)

        self.assertEqual(first.paginator.count, second.paginator.count)
        self.assertEqual(first.paginator.num_pages, second.paginator.num_pages)
        self.assertEqual(
            [row.record["code"] for row in first.paginator.page(2) if row.role == RowRole.NORMAL],
            [row.record["code"] for row in second.paginator.page(2) if row.role == RowRole.NORMAL],
        )
        self.assertEqual(
            page_codes(second.paginator.page(1)),
            ["changed-guide-content", "A", "B", "remark"],
        )

    def test_lazy_paginator_keeps_lower_bound_rules(self):
        table = make_table([{"code": value} for value in "ABC"], with_pins=True)
        table.paginate(paginator_class=tables.LazyPaginator, per_page=2)

        self.assertIsInstance(table.paginator, tables.LazyPaginator)
        self.assertEqual(page_codes(table.page), ["guide", "A", "B", "remark"])
        self.assertEqual(page_codes(table.paginator.page(2)), ["guide", "C", "remark"])
        # The look-ahead established the second page from regular records only.
        self.assertEqual(table.paginator.num_pages, 2)

    def test_rendered_paginated_html_has_role_order_and_pinned_classes(self):
        request = build_request("/")
        table = make_table([{"code": value} for value in "ABC"], with_pins=True)
        table.paginate(per_page=2)
        root = parse(table.as_html(request))
        rows = root.findall(".//tbody/tr")

        self.assertEqual(len(rows), 4)
        cells = [[cell.text_content() for cell in row.findall("td")] for row in rows]
        self.assertEqual([row[0] for row in cells], ["guide", "A", "B", "remark"])
        self.assertIn("pinned-row", rows[0].attrib.get("class", ""))
        self.assertIn("pinned-row", rows[-1].attrib.get("class", ""))

    def test_default_unpaginated_html_still_renders_fixed_rows_for_empty_data(self):
        request = build_request("/")
        table = make_table([], with_pins=True)
        root = parse(table.as_html(request))
        rows = root.findall(".//tbody/tr")

        self.assertEqual(len(rows), 2)
        self.assertEqual(
            [row.findall("td")[0].text_content() for row in rows], ["guide", "remark"]
        )

        # After business pagination the empty regular set yields no fabricated
        # page, while the count remains explicitly available.
        table.paginate(per_page=2)
        paginated_root = parse(table.as_html(request))
        self.assertEqual(paginated_root.findall(".//tbody/tr"), [])
        self.assertEqual(table.paginator.count, 0)
