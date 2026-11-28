import tablib
from core.models import SupplementaryImport
from django.test import TestCase

from import_export import fields, resources, results, widgets


class TrackingCharWidget(widgets.CharWidget):
    """CharWidget which records every value it is asked to convert."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cleaned = []

    def clean(self, value, row=None, **kwargs):
        self.cleaned.append(value)
        return super().clean(value, row=row, **kwargs)


class FailingWidget(widgets.Widget):
    def clean(self, value, row=None, **kwargs):
        if value not in (None, ""):
            raise ValueError("not a valid value")
        return None


class PartialUpdateFieldTest(TestCase):
    def setUp(self):
        self.widget = TrackingCharWidget()
        self.field = fields.Field(
            column_name="note",
            attribute="note",
            widget=self.widget,
            partial_update=True,
        )

    def test_missing_column_is_not_handled_by_field(self):
        # Resource.import_field() skips columns absent from the row entirely,
        # so clean() is never reached and the widget is not called.
        with self.assertRaises(KeyError):
            self.field.clean({})
        self.assertEqual([], self.widget.cleaned)

    def test_whitespace_cell_skips_widget_and_returns_sentinel(self):
        for raw in ("", " ", "\t", "  \n "):
            self.assertIs(
                fields.SKIP_FIELD, self.field.clean({"note": raw})
            )
        self.assertEqual([], self.widget.cleaned)

    def test_null_marker_clears_without_calling_widget(self):
        self.assertIs(
            fields.CLEAR_FIELD, self.field.clean({"note": "NULL"})
        )
        self.assertEqual([], self.widget.cleaned)

    def test_custom_null_marker(self):
        field = fields.Field(
            column_name="note",
            attribute="note",
            partial_update=True,
            null_marker="~",
        )
        self.assertIs(fields.CLEAR_FIELD, field.clean({"note": "~"}))
        # the default marker is now an ordinary value
        self.assertEqual("NULL", field.clean({"note": "NULL"}))

    def test_disabled_null_marker_is_treated_as_text(self):
        field = fields.Field(
            column_name="note",
            attribute="note",
            partial_update=True,
            null_marker=None,
        )
        self.assertEqual("NULL", field.clean({"note": "NULL"}))

    def test_doubled_marker_is_unescaped_and_passed_to_widget(self):
        self.assertEqual("NULL", self.field.clean({"note": "NULLNULL"}))
        self.assertEqual(["NULL"], self.widget.cleaned)

    def test_escape_can_be_disabled(self):
        field = fields.Field(
            column_name="note",
            attribute="note",
            partial_update=True,
            escape_marker=False,
        )
        self.assertEqual("NULLNULL", field.clean({"note": "NULLNULL"}))

    def test_ordinary_value_goes_through_widget(self):
        self.assertEqual("hello", self.field.clean({"note": "hello"}))
        self.assertEqual(["hello"], self.widget.cleaned)

    def test_save_keeps_existing_value_for_skip_sentinel(self):
        instance = SupplementaryImport(note="keep")
        self.field.save(instance, {"note": "   "})
        self.assertEqual("keep", instance.note)

    def test_save_writes_none_for_clear_sentinel(self):
        instance = SupplementaryImport(note="keep")
        self.field.save(instance, {"note": "NULL"})
        self.assertIsNone(instance.note)

    def test_non_partial_field_keeps_legacy_behaviour(self):
        field = fields.Field(column_name="note", attribute="note")
        # markers and whitespace are ordinary values for a standard field
        self.assertEqual("NULL", field.clean({"note": "NULL"}))
        self.assertEqual(" ", field.clean({"note": " "}))


class SupplementaryImportResource(resources.ModelResource):
    note = fields.Field(
        attribute="note",
        column_name="note",
        widget=TrackingCharWidget(),
        partial_update=True,
    )

    class Meta:
        model = SupplementaryImport
        fields = ("id", "name", "note", "price")


class PartialUpdateResourceTest(TestCase):
    def setUp(self):
        self.resource = SupplementaryImportResource()
        self.note_widget = self.resource.fields["note"].widget
        self.instance = SupplementaryImport.objects.create(name="row", note="keep")

    def _import(self, headers, values, dry_run):
        dataset = tablib.Dataset(headers=headers)
        dataset.append(values)
        return self.resource.import_data(dataset, dry_run=dry_run)

    def _note_diff(self, result):
        idx = self.resource.get_diff_headers().index("note")
        return result.rows[0].diff[idx]

    def test_missing_column_keeps_old_value_in_preview_and_import(self):
        for dry_run in (True, False):
            result = self._import(
                ["id", "name"], [self.instance.pk, "row"], dry_run
            )
            self.assertEqual(1, result.totals["update"])
            self.assertNotIn("<del", self._note_diff(result))
            self.assertNotIn("<ins", self._note_diff(result))

        self.instance.refresh_from_db()
        self.assertEqual("keep", self.instance.note)
        # the omitted column never reaches the note widget
        self.assertEqual([], self.note_widget.cleaned)

    def test_whitespace_cell_keeps_old_value_in_preview_and_import(self):
        for dry_run in (True, False):
            result = self._import(
                ["id", "name", "note"],
                [self.instance.pk, "row", "   "],
                dry_run,
            )
            self.assertEqual(1, result.totals["update"])
            self.assertNotIn("<del", self._note_diff(result))
            self.assertNotIn("<ins", self._note_diff(result))

        self.instance.refresh_from_db()
        self.assertEqual("keep", self.instance.note)
        self.assertEqual([], self.note_widget.cleaned)

    def test_null_marker_sets_sql_null_in_preview_and_import(self):
        # the preview must report the change from "keep" to NULL
        preview = self._import(
            ["id", "name", "note"],
            [self.instance.pk, "row", "NULL"],
            dry_run=True,
        )
        self.assertEqual(1, preview.totals["update"])
        self.assertIn("<del", self._note_diff(preview))
        self.instance.refresh_from_db()
        self.assertEqual("keep", self.instance.note)
        self.assertEqual([], self.note_widget.cleaned)

        # the real import applies exactly the same interpretation
        self._import(
            ["id", "name", "note"],
            [self.instance.pk, "row", "NULL"],
            dry_run=False,
        )
        self.instance.refresh_from_db()
        self.assertIsNone(self.instance.note)
        self.assertEqual([], self.note_widget.cleaned)

    def test_ordinary_note_is_converted_by_widget(self):
        result = self._import(
            ["id", "name", "note"],
            [self.instance.pk, "row", "new note"],
            dry_run=False,
        )
        self.assertEqual(1, result.totals["update"])
        self.instance.refresh_from_db()
        self.assertEqual("new note", self.instance.note)
        self.assertIn("new note", self.note_widget.cleaned)

    def test_literal_marker_text_can_be_imported(self):
        result = self._import(
            ["id", "name", "note"],
            [self.instance.pk, "row", "NULLNULL"],
            dry_run=False,
        )
        self.assertEqual(1, result.totals["update"])
        self.instance.refresh_from_db()
        self.assertEqual("NULL", self.instance.note)
        self.assertEqual(["NULL"], self.note_widget.cleaned)

    def test_new_row_without_column_uses_model_default(self):
        result = self._import(["name"], ["brand new"], dry_run=False)
        self.assertEqual(1, result.totals["new"])
        created = SupplementaryImport.objects.get(name="brand new")
        self.assertIsNone(created.note)

    def test_new_row_with_marker_still_clears(self):
        result = self._import(
            ["name", "note"], ["brand new", "NULL"], dry_run=False
        )
        self.assertEqual(1, result.totals["new"])
        created = SupplementaryImport.objects.get(name="brand new")
        self.assertIsNone(created.note)

    def test_validation_error_on_other_column_does_not_take_old_note(self):
        class FailingPriceResource(resources.ModelResource):
            note = fields.Field(
                attribute="note",
                column_name="note",
                partial_update=True,
            )
            price = fields.Field(
                attribute="price",
                column_name="price",
                widget=FailingWidget(),
            )

            class Meta:
                model = SupplementaryImport
                fields = ("id", "name", "note", "price")

        resource = FailingPriceResource()
        dataset = tablib.Dataset(headers=["id", "name", "note", "price"])
        dataset.append([self.instance.pk, "row", "NULL", "abc"])

        result = resource.import_data(dataset, dry_run=True, raise_errors=False)
        self.assertTrue(result.has_validation_errors())
        self.assertEqual(1, result.totals[results.RowResult.IMPORT_TYPE_INVALID])
        invalid = result.invalid_rows[0]
        # the error is attributed to the price column, not note
        self.assertIn("price", invalid.field_specific_errors)
        self.assertNotIn("note", invalid.field_specific_errors)

        # and the failed, real submission leaves the persisted note untouched
        result = resource.import_data(dataset, dry_run=False, raise_errors=False)
        self.assertTrue(result.has_validation_errors())
        self.instance.refresh_from_db()
        self.assertEqual("keep", self.instance.note)
