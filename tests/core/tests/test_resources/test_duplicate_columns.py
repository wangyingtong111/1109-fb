from decimal import Decimal

import tablib
from core.models import Book
from django.test import TestCase

from import_export import exceptions, fields, resources, widgets


class BaseAmountResource(resources.ModelResource):
    amount = fields.Field(
        column_name="Amount", attribute="price", widget=widgets.DecimalWidget()
    )

    class Meta:
        model = Book
        fields = ("id", "name", "amount")


class CheckedAmountResource(BaseAmountResource):
    class Meta(BaseAmountResource.Meta):
        check_duplicate_columns = True


class MergingAmountResource(BaseAmountResource):
    class Meta(BaseAmountResource.Meta):
        check_duplicate_columns = True
        merge_equal_duplicate_columns = True
        import_column_aliases = {"Legacy Amount": "amount"}


class DuplicateColumnCheckTest(TestCase):
    """
    A file containing two columns with the same title must not be imported
    by silently keeping only the last value.  Both the import preview
    (``dry_run``) and the real import must report the position, original
    title and target field of each duplicated column as a whole-file (base)
    error, and no row may be saved.
    """

    def setUp(self):
        super().setUp()
        self.resource = CheckedAmountResource()
        self.dataset = tablib.Dataset(
            headers=[
                "id",
                "name",
                "Custom A",
                "Custom B",
                "Amount",
                "Custom C",
                "Custom D",
                "Custom E",
                "Amount",
            ]
        )
        self.dataset.append([1, "Book A", "a", "b", "5", "c", "d", "e", "9"])

    def assert_duplicate_error_reported(self, result):
        self.assertTrue(result.has_errors())
        self.assertEqual(1, len(result.base_errors))
        error = result.base_errors[0].error
        self.assertIsInstance(error, exceptions.DuplicateColumnError)
        # both original columns and the target field are identified
        self.assertEqual("amount", error.field_name)
        self.assertEqual([(5, "Amount"), (9, "Amount")], error.columns)
        message = str(error)
        self.assertIn("column 5 ('Amount')", message)
        self.assertIn("column 9 ('Amount')", message)
        self.assertIn("amount", message)
        # no rows were imported
        self.assertEqual([], result.rows)

    def test_preview_reports_duplicate_columns(self):
        result = self.resource.import_data(self.dataset, dry_run=True)
        self.assert_duplicate_error_reported(result)
        self.assertEqual(0, Book.objects.count())

    def test_import_reports_duplicate_columns_and_saves_nothing(self):
        result = self.resource.import_data(self.dataset)
        self.assert_duplicate_error_reported(result)
        # the overwritten value must not be saved
        self.assertEqual(0, Book.objects.count())

    def test_raise_errors_raises_import_error(self):
        with self.assertRaises(exceptions.ImportError) as cm:
            self.resource.import_data(self.dataset, raise_errors=True)
        self.assertIsInstance(cm.exception.error, exceptions.DuplicateColumnError)
        self.assertEqual(0, Book.objects.count())

    def test_get_duplicate_columns_traces_columns_to_field(self):
        groups = self.resource.get_duplicate_columns(self.dataset.headers)
        self.assertEqual(1, len(groups))
        group = groups[0]
        self.assertEqual("amount", group["field_name"])
        self.assertEqual("Amount", group["column_name"])
        self.assertEqual([(5, "Amount"), (9, "Amount")], group["columns"])

    def test_check_disabled_keeps_legacy_last_value_behavior(self):
        # without the opt-in check, rows are built with dict() and the last
        # value wins, as before
        result = BaseAmountResource().import_data(self.dataset)
        self.assertFalse(result.has_errors())
        self.assertEqual(Decimal("9"), Book.objects.get().price)

    def test_check_enabled_without_duplicates_imports_normally(self):
        dataset = tablib.Dataset(headers=["id", "name", "Amount"])
        dataset.append([1, "Book A", "5"])
        result = self.resource.import_data(dataset)
        self.assertFalse(result.has_errors())
        self.assertEqual(Decimal("5"), Book.objects.get().price)

    def test_undeclared_columns_are_out_of_scope(self):
        # duplicated columns which do not map to a declared import field
        # are ignored by the check, as they are during import
        dataset = tablib.Dataset(
            headers=["id", "name", "Custom Field", "Amount", "Custom Field"]
        )
        dataset.append([1, "Book A", "x", "5", "y"])
        result = self.resource.import_data(dataset)
        self.assertFalse(result.has_errors())
        self.assertEqual(Decimal("5"), Book.objects.get().price)


class MergeEqualDuplicateColumnsTest(TestCase):
    """
    With equal-value merging enabled, a deprecated column title and the
    current title can appear together.  Equivalence is confirmed with the
    field's normal parsing; rows whose values cannot be reconciled fail
    individually while the other rows are imported.
    """

    def setUp(self):
        super().setUp()
        self.resource = MergingAmountResource()
        self.dataset = tablib.Dataset(
            headers=["id", "name", "Amount", "Legacy Amount", "Custom Field"]
        )
        # the current title holds "05", the old title holds 5: equal once
        # parsed by the field's widget
        self.dataset.append([1, "Book 1", "05", "5", "custom-a"])
        # a record without any conflict
        self.dataset.append([2, "Book 2", "7", "7", "custom-b"])
        # the value of the current column cannot be converted
        self.dataset.append([3, "Book 3", "not-a-number", "5", "custom-c"])
        # the two columns hold different values
        self.dataset.append([4, "Book 4", "5", "9", "custom-d"])
        # an empty old column never conflicts
        self.dataset.append([5, "Book 5", "8", "", "custom-e"])

    def test_get_duplicate_columns_traces_both_titles_to_same_field(self):
        groups = self.resource.get_duplicate_columns(self.dataset.headers)
        self.assertEqual(1, len(groups))
        group = groups[0]
        self.assertEqual("amount", group["field_name"])
        self.assertEqual([(3, "Amount"), (4, "Legacy Amount")], group["columns"])

    def test_preview_reports_row_errors_without_saving(self):
        result = self.resource.import_data(self.dataset, dry_run=True)
        self.assertEqual([], result.base_errors)
        self.assertEqual([3, 4], [row.number for row in result.error_rows])
        self.assertEqual(0, Book.objects.count())

    def test_merge_import(self):
        # no transaction, so that valid rows are saved while the rows
        # which cannot be reconciled fail individually
        result = self.resource.import_data(self.dataset, use_transactions=False)
        # structural check passes: errors are reported row by row
        self.assertEqual([], result.base_errors)
        self.assertEqual(3, result.totals["new"])
        self.assertEqual(2, result.totals["error"])

        # merged rows are saved using the field's normal conversion
        self.assertEqual(Decimal("5"), Book.objects.get(name="Book 1").price)
        self.assertEqual(Decimal("7"), Book.objects.get(name="Book 2").price)
        self.assertEqual(Decimal("8"), Book.objects.get(name="Book 5").price)
        self.assertFalse(Book.objects.filter(name="Book 3").exists())
        self.assertFalse(Book.objects.filter(name="Book 4").exists())

        # the undeclared custom column plays no part in the errors
        self.assertEqual([3, 4], [row.number for row in result.error_rows])

        # a conversion failure identifies the specific original column
        error_3 = result.error_rows[0].errors[0].error
        self.assertIsInstance(error_3, exceptions.DuplicateColumnError)
        self.assertEqual("amount", error_3.field_name)
        self.assertEqual([(3, "Amount")], error_3.columns)
        self.assertIn("column 3 ('Amount')", str(error_3))

        # differing values identify both original columns
        error_4 = result.error_rows[1].errors[0].error
        self.assertIsInstance(error_4, exceptions.DuplicateColumnError)
        self.assertEqual([(3, "Amount"), (4, "Legacy Amount")], error_4.columns)
        self.assertIn("column 3 ('Amount')", str(error_4))
        self.assertIn("column 4 ('Legacy Amount')", str(error_4))

    def test_raise_errors_raises_import_error_for_row(self):
        with self.assertRaises(exceptions.ImportError) as cm:
            self.resource.import_data(self.dataset, raise_errors=True)
        self.assertIsInstance(cm.exception.error, exceptions.DuplicateColumnError)

    def test_single_legacy_column_imports_via_alias(self):
        # an existing single-column file using the old title imports with
        # the field's normal conversion
        dataset = tablib.Dataset(headers=["id", "name", "Legacy Amount"])
        dataset.append([1, "Book 1", "05"])
        result = self.resource.import_data(dataset)
        self.assertFalse(result.has_errors())
        self.assertEqual(Decimal("5"), Book.objects.get().price)


class InvalidAliasConfigurationTest(TestCase):
    def test_alias_referencing_unknown_field_is_a_base_error(self):
        class BrokenResource(BaseAmountResource):
            class Meta(BaseAmountResource.Meta):
                check_duplicate_columns = True
                import_column_aliases = {"Legacy Amount": "nonexistent"}

        dataset = tablib.Dataset(headers=["id", "name", "Amount"])
        dataset.append([1, "Book A", "5"])
        result = BrokenResource().import_data(dataset)
        self.assertTrue(result.has_errors())
        self.assertEqual(1, len(result.base_errors))
        self.assertIsInstance(result.base_errors[0].error, exceptions.FieldError)
        self.assertEqual(0, Book.objects.count())
