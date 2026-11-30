import tablib
from core.models import TenantScoped
from django.test import TestCase

from import_export import instance_loaders, resources
from import_export.results import RowResult


class TenantScopedResource(resources.ModelResource):
    class Meta:
        model = TenantScoped
        fields = ("id", "tenant", "code", "title")
        import_id_fields = ("tenant", "code")
        instance_loader_class = instance_loaders.CachedInstanceLoader


class CachedLoaderCompositeImportTest(TestCase):
    """End-to-end behaviour of :class:`CachedInstanceLoader` with a composite
    import identity (``tenant`` + ``code``).
    """

    def setUp(self):
        self.resource = TenantScopedResource()

    def _dataset(self, *rows):
        dataset = tablib.Dataset(headers=["tenant", "code", "title"])
        for row in rows:
            dataset.append(list(row))
        return dataset

    def test_second_row_with_same_identity_is_update(self):
        # Importing title "a" then title "b" for the same identity must create
        # only one object; the second row is an update and the stored title is
        # "b".  A row for another tenant with the same code is a separate
        # object because the full composite identity is used for lookup.
        dataset = self._dataset(
            ("ZX", "X1", "a"),
            ("ZX", "X1", "b"),
            ("ZY", "X1", "c"),
        )

        result = self.resource.import_data(dataset, raise_errors=True)

        self.assertFalse(result.has_errors())
        self.assertEqual(2, TenantScoped.objects.count())
        self.assertEqual(result.totals["new"], 2)
        self.assertEqual(result.totals["update"], 1)
        self.assertEqual(
            [row.import_type for row in result.rows],
            [
                RowResult.IMPORT_TYPE_NEW,
                RowResult.IMPORT_TYPE_UPDATE,
                RowResult.IMPORT_TYPE_NEW,
            ],
        )
        zx = TenantScoped.objects.get(tenant="ZX", code="X1")
        self.assertEqual(zx.title, "b")
        self.assertEqual(
            TenantScoped.objects.get(tenant="ZY", code="X1").title, "c"
        )

    def test_failed_first_row_does_not_poison_later_valid_row(self):
        # The first row instantiates an object but fails validation; the
        # second row has the same identity and is valid.  The failed row's
        # dirty attributes must not be reused, so the valid row is persisted as
        # a brand new object with its own title.
        class FailingFirstRowResource(TenantScopedResource):
            def validate_instance(self, instance, errors, validate_unique=True):
                if instance.title == "bad":
                    from django.core.exceptions import ValidationError

                    raise ValidationError({"title": "forced failure"})
                super().validate_instance(instance, errors, validate_unique)

        resource = FailingFirstRowResource()
        dataset = self._dataset(
            ("ZX", "X1", "bad"),
            ("ZX", "X1", "good"),
        )

        result = resource.import_data(dataset)

        self.assertTrue(result.has_validation_errors())
        self.assertEqual(
            result.rows[0].import_type, RowResult.IMPORT_TYPE_INVALID
        )
        self.assertEqual(result.rows[1].import_type, RowResult.IMPORT_TYPE_NEW)
        self.assertEqual(1, TenantScoped.objects.count())
        stored = TenantScoped.objects.get(tenant="ZX", code="X1")
        self.assertEqual(stored.title, "good")

    def test_failed_save_does_not_poison_later_valid_row(self):
        # The instance is instantiated and its attributes populated, but the
        # database save itself raises before anything is persisted.  The later
        # valid row with the same identity must still be created rather than
        # reusing the failed row's instance.
        class FailingSaveResource(TenantScopedResource):
            def do_instance_save(self, instance, is_create):
                if instance.title == "bad":
                    raise RuntimeError("forced save failure")
                super().do_instance_save(instance, is_create)

        resource = FailingSaveResource()
        dataset = self._dataset(
            ("ZX", "X1", "bad"),
            ("ZX", "X1", "good"),
        )

        result = resource.import_data(dataset, use_transactions=False)

        self.assertTrue(result.has_errors())
        self.assertEqual(result.rows[0].import_type, RowResult.IMPORT_TYPE_ERROR)
        self.assertEqual(result.rows[1].import_type, RowResult.IMPORT_TYPE_NEW)
        self.assertEqual(1, TenantScoped.objects.count())
        stored = TenantScoped.objects.get(tenant="ZX", code="X1")
        self.assertEqual(stored.title, "good")

    def test_dry_run_then_real_import_on_reused_resource(self):
        # A dry run stages rows in memory only.  Reusing the same resource for
        # the real import afterwards must start from the actual (empty)
        # database state: the preview receipts, commit counts and final rows
        # all match a fresh import.
        dataset = self._dataset(
            ("ZX", "X1", "a"),
            ("ZX", "X1", "b"),
        )

        preview = self.resource.import_data(dataset, dry_run=True)
        self.assertEqual(preview.totals["new"], 1)
        self.assertEqual(preview.totals["update"], 1)
        self.assertEqual(
            [row.import_type for row in preview.rows],
            [RowResult.IMPORT_TYPE_NEW, RowResult.IMPORT_TYPE_UPDATE],
        )
        # The preview diff for the update row renders the final title "b".
        title_index = preview.diff_headers.index("title")
        self.assertIn("b", preview.rows[1].diff[title_index])
        self.assertEqual(0, TenantScoped.objects.count())

        committed = self.resource.import_data(dataset, raise_errors=True)
        self.assertEqual(committed.totals["new"], 1)
        self.assertEqual(committed.totals["update"], 1)
        self.assertEqual(1, TenantScoped.objects.count())
        self.assertEqual(
            TenantScoped.objects.get(tenant="ZX", code="X1").title, "b"
        )

    def test_dry_run_with_transaction_abort_leaves_no_staged_state(self):
        # When a transaction is aborted mid-import, staged identities from
        # rows processed before the abort must not survive as database state,
        # neither in the database nor in a subsequent real import.
        class AbortingResource(TenantScopedResource):
            def after_import_row(self, row, row_result, **kwargs):
                if row["title"] == "boom":
                    raise RuntimeError("abort")

        resource = AbortingResource()
        dataset = self._dataset(
            ("ZX", "X1", "a"),
            ("ZX", "X1", "boom"),
        )

        result = resource.import_data(dataset)
        self.assertTrue(result.has_errors())
        self.assertEqual(0, TenantScoped.objects.count())

        # A fresh import against the same data sees no leftover staged row.
        follow_up = TenantScopedResource().import_data(
            self._dataset(("ZX", "X1", "a"), ("ZX", "X1", "b")),
            raise_errors=True,
        )
        self.assertEqual(follow_up.totals["new"], 1)
        self.assertEqual(follow_up.totals["update"], 1)
        self.assertEqual(
            TenantScoped.objects.get(tenant="ZX", code="X1").title, "b"
        )


class UncachedLoaderBehaviourTest(TestCase):
    """The original behaviour of the non-caching loader must be retained."""

    class UncachedTenantResource(resources.ModelResource):
        class Meta:
            model = TenantScoped
            fields = ("id", "tenant", "code", "title")
            import_id_fields = ("tenant", "code")
            instance_loader_class = instance_loaders.ModelInstanceLoader

    def test_uncached_loader_hits_database_for_every_row(self):
        # ModelInstanceLoader keeps no in-memory cache: the second row is
        # resolved by another database lookup, which finds the row saved by the
        # first row on the same connection.  This pre-existing behaviour is
        # unchanged, and produces the same create/update receipts as the cached
        # loader while issuing a query per row.
        resource = self.UncachedTenantResource()
        dataset = tablib.Dataset(headers=["tenant", "code", "title"])
        dataset.append(["ZX", "X1", "a"])
        dataset.append(["ZX", "X1", "b"])

        result = resource.import_data(dataset, raise_errors=True)

        self.assertFalse(result.has_errors())
        self.assertEqual(result.totals["new"], 1)
        self.assertEqual(result.totals["update"], 1)
        self.assertEqual(1, TenantScoped.objects.count())
        self.assertEqual(
            TenantScoped.objects.get(tenant="ZX", code="X1").title, "b"
        )


class CachedLoaderPreexistingInstanceTest(TestCase):
    """Instances already present before the import keep working as updates."""

    def test_preexisting_instance_is_updated_and_restaged(self):
        existing = TenantScoped.objects.create(
            tenant="ZX", code="X1", title="original"
        )
        resource = TenantScopedResource()
        dataset = tablib.Dataset(headers=["tenant", "code", "title"])
        dataset.append(["ZX", "X1", "updated"])

        result = resource.import_data(dataset, raise_errors=True)

        self.assertEqual(result.totals["update"], 1)
        existing.refresh_from_db()
        self.assertEqual(existing.title, "updated")
        self.assertEqual(1, TenantScoped.objects.count())


class CachedLoaderBulkImportTest(TestCase):
    """Staging also works when instances are persisted in bulk."""

    def setUp(self):
        class BulkTenantResource(TenantScopedResource):
            class Meta(TenantScopedResource.Meta):
                fields = ("tenant", "code", "title")
                use_bulk = True

        self.resource = BulkTenantResource()

    def test_duplicate_identity_in_bulk_batch_is_single_create(self):
        dataset = tablib.Dataset(headers=["tenant", "code", "title"])
        dataset.append(["ZX", "X1", "a"])
        dataset.append(["ZX", "X1", "b"])

        result = self.resource.import_data(dataset, raise_errors=True)

        self.assertFalse(result.has_errors())
        self.assertEqual(1, TenantScoped.objects.count())
        self.assertEqual(
            TenantScoped.objects.get(tenant="ZX", code="X1").title, "b"
        )
        self.assertEqual(result.totals["new"], 1)
        self.assertEqual(result.totals["update"], 1)


class CachedLoaderUnitTest(TestCase):
    def setUp(self):
        self.resource = TenantScopedResource()

    def _loader(self, *rows):
        dataset = tablib.Dataset(headers=["tenant", "code", "title"])
        for row in rows:
            dataset.append(list(row))
        return instance_loaders.CachedInstanceLoader(self.resource, dataset), dataset

    def test_composite_cache_key_resolves_existing_instance(self):
        obj = TenantScoped.objects.create(tenant="ZX", code="X1", title="a")
        loader, dataset = self._loader(("ZX", "X1", "a"))

        self.assertEqual(loader.get_instance(dataset.dict[0]), obj)

    def test_uncache_only_removes_staged_entries(self):
        existing = TenantScoped.objects.create(
            tenant="ZX", code="X1", title="original"
        )
        loader, _ = self._loader(("ZX", "X1", "a"), ("ZX", "X2", "b"))

        staged = TenantScoped(tenant="ZX", code="X2", title="b")
        self.assertTrue(loader.cache_instance(staged))
        # Updating an already cached (db-loaded) entry is not a new staging.
        self.assertFalse(loader.cache_instance(existing))

        loader.uncache_instance(staged)
        self.assertNotIn(("ZX", "X2"), loader.all_instances)
        # The pre-existing entry survives uncache calls.
        self.assertEqual(loader.all_instances[("ZX", "X1")], existing)

    def test_base_loader_cache_hooks_are_noop(self):
        loader = instance_loaders.ModelInstanceLoader(self.resource)
        self.assertFalse(loader.cache_instance(object()))
        self.assertIsNone(loader.uncache_instance(object()))

    def test_failed_row_identity_is_absent_after_uncache(self):
        loader, _ = self._loader(("ZX", "X1", "a"))
        staged = TenantScoped(tenant="ZX", code="X1", title="a")

        self.assertTrue(loader.cache_instance(staged))
        self.assertIn(("ZX", "X1"), loader.all_instances)

        loader.uncache_instance(staged)
        self.assertNotIn(("ZX", "X1"), loader.all_instances)
        self.assertNotIn(("ZX", "X1"), loader._staged_keys)
        # A subsequent lookup for the same identity behaves like a new row.
        self.assertIsNone(loader.get_instance(loader.dataset.dict[0]))

    def test_empty_import_id_fields_leaves_cache_empty(self):
        # With no import identity there is nothing to key on, so the loader
        # stays empty and every row is treated as new.
        resource = resources.modelresource_factory(TenantScoped)()
        resource._meta.import_id_fields = []
        resource._meta.instance_loader_class = (
            instance_loaders.CachedInstanceLoader
        )
        dataset = tablib.Dataset(headers=["tenant", "code", "title"])
        dataset.append(["ZX", "X1", "a"])
        loader = instance_loaders.CachedInstanceLoader(resource, dataset)

        self.assertEqual(loader.all_instances, {})
        self.assertIsNone(loader.get_instance(dataset.dict[0]))
