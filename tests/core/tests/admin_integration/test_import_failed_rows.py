from io import StringIO

from core.models import Stock
from core.tests.admin_integration.mixins import AdminTestMixin
from django.test.testcases import TestCase
from tablib import Dataset

from import_export.constants import FORM_FIELD_PREFIX, IMPORT_EXPORT_ERROR_COLUMN


STOCK_IMPORT_URL = "/admin/core/stock/import/"
STOCK_FAILED_ROWS_URL = "/admin/core/stock/import/failed-rows/"


def _csv(headers, rows):
    lines = [",".join(headers)]
    lines.extend(
        ",".join("" if value is None else str(value) for value in row)
        for row in rows
    )
    return "\r\n".join(lines) + "\r\n"


class FailedRowsDownloadTests(AdminTestMixin, TestCase):
    """End-to-end behaviour for downloading and re-importing failed rows."""

    def _post(self, csv_text):
        data = {
            f"{FORM_FIELD_PREFIX}format": "0",
            "import_file": StringIO(csv_text),
        }
        return self.client.post(STOCK_IMPORT_URL, data)

    def _download_params(self, response):
        query = response.context["failed_rows_download_query"]
        return dict(pair.split("=", 1) for pair in query.split("&"))

    def test_download_link_uses_generated_diagnostic_and_keeps_user_columns(self):
        # The source already has a user "Error" column and an "Units" column.
        # Row 1 keeps its upstream values and fails with "missing units";
        # row 2 passes validation but raises a different error when written.
        csv_text = _csv(
            ["id", "sku", "Units", "Error"],
            [
                ["1", "SKU-1", "", "upstream"],
                ["2", "SKU-FAIL-ON-WRITE", "5", "upstream"],
            ],
        )
        response = self._post(csv_text)

        result = response.context["result"]
        self.assertTrue(
            result.has_errors() or result.has_validation_errors()
        )
        headers = result.failed_dataset.headers
        # user columns survive in their original order and names
        self.assertEqual(
            ["id", "sku", "Units", "Error", IMPORT_EXPORT_ERROR_COLUMN], headers
        )
        rows = {row["sku"]: row for row in result.failed_dataset.dict}
        self.assertEqual("upstream", rows["SKU-1"]["Error"])
        self.assertIn("missing units", rows["SKU-1"][IMPORT_EXPORT_ERROR_COLUMN])
        self.assertEqual("upstream", rows["SKU-FAIL-ON-WRITE"]["Error"])
        self.assertIn(
            "write failed", rows["SKU-FAIL-ON-WRITE"][IMPORT_EXPORT_ERROR_COLUMN]
        )

        # the common preview entry exposes a working download link
        self.assertIn("failed_rows_download_query", response.context)
        body = response.content.decode()
        self.assertIn("download-failed-rows-link", body)
        self.assertIn(STOCK_FAILED_ROWS_URL, body)
        params = self._download_params(response)
        download = self.client.get(STOCK_FAILED_ROWS_URL, params)
        self.assertEqual(200, download.status_code)
        self.assertEqual("text/csv", download["Content-Type"])
        self.assertIn("attachment;", download["Content-Disposition"])
        self.assertIn("failed-rows", download["Content-Disposition"])
        reloaded = Dataset().load(download.content.decode(), format="csv")
        self.assertEqual(headers, reloaded.headers)
        downloaded = {row[1]: row for row in reloaded}
        self.assertEqual("upstream", downloaded["SKU-1"][3])
        self.assertIn("missing units", downloaded["SKU-1"][4])
        self.assertIn("write failed", downloaded["SKU-FAIL-ON-WRITE"][4])

    def test_reimport_does_not_overwrite_user_error_or_readd_diagnostic(self):
        csv_text = _csv(
            ["id", "sku", "Units", "Error"],
            [["1", "SKU-1", "", "upstream"]],
        )
        first = self._post(csv_text)
        params = self._download_params(first)
        download = self.client.get(STOCK_FAILED_ROWS_URL, params)
        report = Dataset().load(download.content.decode(), format="csv")

        # Fix the business value in the downloaded file and re-import. The user
        # "Error" column keeps its value; the generated diagnostic column is
        # stripped rather than treated as a new business field.
        fixed = Dataset(headers=report.headers)
        for row in report:
            values = list(row)
            values[report.headers.index("Units")] = "7"
            fixed.append(values)
        fixed_csv = fixed.export("csv")
        preview = self.client.post(
            STOCK_IMPORT_URL,
            {
                f"{FORM_FIELD_PREFIX}format": "0",
                "import_file": StringIO(fixed_csv),
            },
        )
        result = preview.context["result"]
        self.assertFalse(result.has_errors())
        self.assertFalse(result.has_validation_errors())
        # confirm the import so the corrected row is actually written
        confirm_data = dict(preview.context["confirm_form"].initial)
        self._prepend_form_prefix(confirm_data)
        confirmed = self.client.post(
            STOCK_IMPORT_URL.replace("import/", "process_import/"),
            confirm_data,
            follow=True,
        )
        self.assertEqual(200, confirmed.status_code)
        stock = Stock.objects.get(sku="SKU-1")
        self.assertEqual(7, stock.units)
        # the diagnostic column was not re-added as a business column
        self.assertNotIn(IMPORT_EXPORT_ERROR_COLUMN, result.diff_headers)

    def test_second_failed_roundtrip_refreshes_diagnostic_and_preserves_columns(self):
        # Include a user column whose name resembles the generated diagnostic,
        # to prove only the exact namespaced header is treated as generated.
        lookalike = IMPORT_EXPORT_ERROR_COLUMN + "-note"
        csv_text = _csv(
            ["id", "sku", "Units", "Error", lookalike],
            [["1", "SKU-1", "", "upstream", "mine"]],
        )
        first = self._post(csv_text)
        report = Dataset().load(
            self.client.get(
                STOCK_FAILED_ROWS_URL, self._download_params(first)
            ).content.decode(),
            format="csv",
        )
        original_headers = list(report.headers)

        # Re-import without fixing anything: it must fail again, and the new
        # report must update the generated diagnostic in place.
        second = self._post(report.export("csv"))
        second_result = second.context["result"]
        self.assertTrue(second_result.has_validation_errors())
        second_headers = second_result.failed_dataset.headers
        # user columns keep order and values; only one diagnostic column exists
        self.assertEqual(original_headers, second_headers)
        self.assertEqual(
            1, second_headers.count(IMPORT_EXPORT_ERROR_COLUMN)
        )
        row = second_result.failed_dataset.dict[0]
        self.assertEqual("upstream", row["Error"])
        self.assertEqual("mine", row[lookalike])
        self.assertIn("missing units", row[IMPORT_EXPORT_ERROR_COLUMN])

        # the refreshed report is downloadable again through the same entry
        params = self._download_params(second)
        download = self.client.get(STOCK_FAILED_ROWS_URL, params)
        final = Dataset().load(download.content.decode(), format="csv")
        self.assertEqual(original_headers, final.headers)
        self.assertEqual("mine", final.dict[0][lookalike])

    def test_download_without_failed_rows_redirects(self):
        # No preview in session -> nothing to download.
        response = self.client.get(
            STOCK_FAILED_ROWS_URL, {"import_file_name": "missing.tmp", "format": "0"}
        )
        self.assertEqual(302, response.status_code)

    def test_preview_keeps_public_columns_and_readable_message(self):
        # A conflict-free file (no user Error column) keeps the normal column /
        # row order and a readable public error message.
        csv_text = _csv(
            ["id", "sku", "Units"],
            [["1", "SKU-1", ""]],
        )
        response = self._post(csv_text)
        result = response.context["result"]
        self.assertEqual(
            ["id", "sku", "Units", IMPORT_EXPORT_ERROR_COLUMN],
            result.failed_dataset.headers,
        )
        message = result.failed_dataset.dict[0][IMPORT_EXPORT_ERROR_COLUMN]
        self.assertIn("missing units", message)
        # the validation-error branch of the preview also offers the download
        body = response.content.decode()
        self.assertIn("download-failed-rows-link", body)
        self.assertIn("failed_rows_download_query", response.context)
