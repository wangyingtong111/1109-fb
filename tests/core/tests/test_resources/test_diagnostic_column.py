import tablib
from core.models import Stock
from core.tests.resources import StockResource
from django.test import TestCase

from import_export.constants import IMPORT_EXPORT_ERROR_COLUMN


class GeneratedDiagnosticColumnTest(TestCase):
    def test_generated_diagnostic_column_is_discarded_on_import(self):
        dataset = tablib.Dataset(
            ["1", "SKU-1", "7", "stale diagnostic"],
            headers=["id", "sku", "Units", IMPORT_EXPORT_ERROR_COLUMN],
        )
        result = StockResource().import_data(dataset, dry_run=True)

        self.assertFalse(result.has_errors())
        self.assertFalse(result.has_validation_errors())
        # the generated column never becomes a business / diff column
        self.assertNotIn(IMPORT_EXPORT_ERROR_COLUMN, result.diff_headers)
        self.assertEqual(["id", "sku", "Units"], result.diff_headers)

    def test_user_columns_are_not_discarded(self):
        lookalike = IMPORT_EXPORT_ERROR_COLUMN + "-note"
        dataset = tablib.Dataset(
            ["1", "SKU-1", "7", "user note", "mine"],
            headers=["id", "sku", "Units", "Error", lookalike],
        )
        resource = StockResource()
        resource.discard_generated_diagnostic_column(dataset)

        # only the exact namespaced header is removed; user columns stay
        self.assertEqual(["id", "sku", "Units", "Error", lookalike], dataset.headers)

    def test_exact_diagnostic_header_is_removed(self):
        dataset = tablib.Dataset(
            ["1", "SKU-1", "7", "stale"],
            headers=["id", "sku", "Units", IMPORT_EXPORT_ERROR_COLUMN],
        )
        StockResource().discard_generated_diagnostic_column(dataset)
        self.assertEqual(["id", "sku", "Units"], dataset.headers)

    def test_failed_dataset_refreshes_diagnostic_and_keeps_user_columns(self):
        dataset = tablib.Dataset(
            ["1", "SKU-1", "", "upstream", "stale"],
            headers=["id", "sku", "Units", "Error", IMPORT_EXPORT_ERROR_COLUMN],
        )
        result = StockResource().import_data(
            dataset, dry_run=True, collect_failed_rows=True
        )

        self.assertTrue(result.has_validation_errors())
        self.assertEqual(
            ["id", "sku", "Units", "Error", IMPORT_EXPORT_ERROR_COLUMN],
            result.failed_dataset.headers,
        )
        row = result.failed_dataset.dict[0]
        self.assertEqual("upstream", row["Error"])
        self.assertIn("missing units", row[IMPORT_EXPORT_ERROR_COLUMN])
        self.assertNotEqual("stale", row[IMPORT_EXPORT_ERROR_COLUMN])
        # nothing was written during the dry run
        self.assertEqual(0, Stock.objects.count())
