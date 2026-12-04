from django.test import SimpleTestCase

import django_tables2 as tables
from django_tables2 import A, Resolution, ResolutionContext


class ResolutionContextTest(SimpleTestCase):
    def test_distinguishes_missing_group_from_explicit_empty(self):
        records = [
            {},  # the approval group does not exist
            {"approval": {"date": None}},  # group exists, field explicitly empty
            {"approval": {"date": "ready"}},  # real value
        ]

        missing = ResolutionContext(records[0]).resolve(A("approval__date"))
        empty = ResolutionContext(records[1]).resolve(A("approval__date"))
        resolved = ResolutionContext(records[2]).resolve(A("approval__date"))

        self.assertEqual(missing.status, Resolution.MISSING)
        self.assertIsNone(missing.value)
        self.assertEqual(missing.path, ("approval",))

        self.assertEqual(empty.status, Resolution.EMPTY)
        self.assertIsNone(empty.value)
        self.assertEqual(empty.path, ("approval", "date"))

        self.assertEqual(resolved.status, Resolution.RESOLVED)
        self.assertEqual(resolved.value, "ready")
        self.assertEqual(resolved.path, ("approval", "date"))

    def test_numeric_zero_is_a_real_business_value(self):
        resolution = ResolutionContext({"count": 0}).resolve("count")

        self.assertEqual(resolution.status, Resolution.RESOLVED)
        self.assertEqual(resolution.value, 0)

    def test_empty_string_is_empty_using_configured_empty_values(self):
        resolution = ResolutionContext({"name": ""}).resolve("name")
        self.assertEqual(resolution.status, Resolution.EMPTY)
        self.assertEqual(resolution.value, "")

        custom = ResolutionContext({"name": "x"}, empty_values=("x",)).resolve("name")
        self.assertEqual(custom.status, Resolution.EMPTY)

    def test_intermediate_none_is_default_status(self):
        resolution = ResolutionContext({"approval": None}).resolve("approval__date")

        self.assertEqual(resolution.status, Resolution.DEFAULT)
        self.assertEqual(resolution.path, ("approval",))

    def test_indexed_lookup_keeps_concrete_leaf_path(self):
        record = {"items": [{"name": "first"}]}
        resolution = ResolutionContext(record).resolve("items__0__name")

        self.assertEqual(resolution.status, Resolution.RESOLVED)
        self.assertEqual(resolution.path, ("items", 0, "name"))
        self.assertEqual(resolution.value, "first")

    def test_out_of_range_index_is_missing(self):
        resolution = ResolutionContext([]).resolve("0__name")
        self.assertEqual(resolution.status, Resolution.MISSING)
        self.assertEqual(resolution.path, (0,))

    def test_short_circuit_dict_key(self):
        resolution = ResolutionContext({"a__b": "flat"}).resolve("a__b")
        self.assertEqual(resolution.status, Resolution.RESOLVED)
        self.assertEqual(resolution.value, "flat")
        self.assertEqual(resolution.path, ())

    def test_status_helper_properties(self):
        missing = ResolutionContext({}).resolve("a__b")
        self.assertTrue(missing.is_missing)
        self.assertFalse(missing.ok)

        resolved = ResolutionContext({"a": 1}).resolve("a")
        self.assertTrue(resolved.is_resolved)
        self.assertTrue(resolved.ok)

    def test_lazy_provider_is_called_once_and_shared(self):
        calls = []

        class Record:
            def approval(self):
                calls.append("approval")
                return {"date": "ready", "by": "auditor"}

        context = ResolutionContext(Record())
        date = context.resolve("approval__date")
        by = context.resolve("approval__by")

        self.assertEqual(date.value, "ready")
        self.assertEqual(by.value, "auditor")
        self.assertEqual(calls, ["approval"])

    def test_lazy_provider_error_is_retained_not_rerun(self):
        calls = []

        class Boom(Exception):
            pass

        boom = Boom("business error")

        class Record:
            def approval(self):
                calls.append("approval")
                raise boom

        context = ResolutionContext(Record())
        date = context.resolve("approval__date")
        by = context.resolve("approval__by")

        self.assertEqual(date.status, Resolution.ERROR)
        self.assertEqual(by.status, Resolution.ERROR)
        # the very same exception instance is reported at both leaves
        self.assertIs(date.error, boom)
        self.assertIs(by.error, boom)
        # the failing callable is never invoked a second time
        self.assertEqual(calls, ["approval"])

    def test_error_does_not_affect_independent_column(self):
        class Boom(Exception):
            pass

        class Record:
            name = "plain"

            def approval(self):
                raise Boom()

        context = ResolutionContext(Record())
        error_resolution = context.resolve("approval__date")
        ok_resolution = context.resolve("name")

        self.assertEqual(error_resolution.status, Resolution.ERROR)
        self.assertEqual(ok_resolution.status, Resolution.RESOLVED)
        self.assertEqual(ok_resolution.value, "plain")

    def test_fresh_context_picks_up_added_data(self):
        record = {}
        first = ResolutionContext(record).resolve("approval__date")
        self.assertEqual(first.status, Resolution.MISSING)

        record["approval"] = {"date": "ready"}
        second = ResolutionContext(record).resolve("approval__date")
        self.assertEqual(second.status, Resolution.RESOLVED)
        self.assertEqual(second.value, "ready")

    def test_alters_data_is_reported_as_error(self):
        class Record:
            def delete(self):
                raise AssertionError

            delete.alters_data = True

        resolution = ResolutionContext(Record()).resolve("delete")
        self.assertEqual(resolution.status, Resolution.ERROR)
        self.assertIsInstance(resolution.error, ValueError)


class TableResolutionTest(SimpleTestCase):
    def _table(self):
        class ApprovalTable(tables.Table):
            date = tables.Column(accessor="approval__date", default="-")

        return ApprovalTable(
            [
                {},
                {"approval": {"date": None}},
                {"approval": {"date": "ready"}},
            ]
        )

    def test_as_resolutions_statuses_and_paths(self):
        header, missing, empty, resolved = list(self._table().as_resolutions())

        self.assertEqual(header, ["Date"])
        self.assertEqual(missing[0].status, Resolution.MISSING)
        self.assertEqual(missing[0].path, ("approval",))
        self.assertEqual(empty[0].status, Resolution.EMPTY)
        self.assertEqual(empty[0].path, ("approval", "date"))
        self.assertEqual(resolved[0].status, Resolution.RESOLVED)
        self.assertEqual(resolved[0].value, "ready")

    def test_render_interface_keeps_default_placeholder(self):
        rendered = [row.get_cell("date") for row in self._table().rows]
        self.assertEqual(rendered, ["-", "-", "ready"])

    def test_get_cell_resolution_uses_shared_context(self):
        calls = []

        class Boom(Exception):
            pass

        boom = Boom()

        class Record:
            name = "row1"

            def approval(self):
                calls.append("approval")
                raise boom

        class ThreeColumnTable(tables.Table):
            name = tables.Column()
            date = tables.Column(accessor="approval__date")
            by = tables.Column(accessor="approval__by")

        table = ThreeColumnTable([Record()])
        header, row = list(table.as_resolutions())

        self.assertEqual(header, ["Name", "Date", "By"])
        name_resolution, date_resolution, by_resolution = row

        self.assertEqual(name_resolution.status, Resolution.RESOLVED)
        self.assertEqual(name_resolution.value, "row1")
        self.assertEqual(date_resolution.status, Resolution.ERROR)
        self.assertEqual(by_resolution.status, Resolution.ERROR)
        self.assertIs(date_resolution.error, boom)
        self.assertIs(by_resolution.error, boom)
        self.assertEqual(calls, ["approval"])

    def test_zero_is_preserved_in_resolutions_and_as_values(self):
        class CountTable(tables.Table):
            count = tables.Column()

        header, row = list(CountTable([{"count": 0}]).as_resolutions())
        self.assertEqual(row[0].status, Resolution.RESOLVED)
        self.assertEqual(row[0].value, 0)

        self.assertEqual(list(CountTable([{"count": 0}]).as_values()), [["Count"], [0]])

    def test_re_reading_table_does_not_reuse_stale_missing(self):
        class ApprovalTable(tables.Table):
            date = tables.Column(accessor="approval__date")

        record = {}
        table = ApprovalTable([record])

        first = list(table.as_resolutions())[1][0]
        self.assertEqual(first.status, Resolution.MISSING)

        record["approval"] = {"date": "ready"}
        second = list(table.as_resolutions())[1][0]
        self.assertEqual(second.status, Resolution.RESOLVED)
        self.assertEqual(second.value, "ready")

    def test_excluded_columns_are_not_part_of_resolutions(self):
        class Table(tables.Table):
            name = tables.Column()
            buttons = tables.Column(exclude_from_export=True)

        header, row = list(Table([{"name": "x", "buttons": "y"}]).as_resolutions())
        self.assertEqual(header, ["Name"])
        self.assertEqual(row[0].value, "x")

    def test_per_column_empty_values_apply_within_shared_context(self):
        class Table(tables.Table):
            name = tables.Column()
            status = tables.Column(empty_values=(None, "", "unknown"))

        header, row = list(
            Table([{"name": "unknown", "status": "unknown"}]).as_resolutions()
        )

        # the default column keeps the value, the custom column marks it empty
        self.assertEqual(row[0].status, Resolution.RESOLVED)
        self.assertEqual(row[0].value, "unknown")
        self.assertEqual(row[1].status, Resolution.EMPTY)
        self.assertEqual(row[1].value, "unknown")
