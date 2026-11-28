from datetime import datetime

import tablib
from core.models import Author, Book
from django.test import TestCase

from import_export import instance_loaders, resources
from import_export.results import RowResult


class BaseInstanceLoaderTest(TestCase):
    def test_get_instance(self):
        instance_loader = instance_loaders.BaseInstanceLoader(None)
        with self.assertRaises(NotImplementedError):
            instance_loader.get_instance(None)


class ModelInstanceLoaderTest(TestCase):
    def setUp(self):
        self.resource = resources.modelresource_factory(Book)()

    def test_get_instance_returns_None_when_params_is_empty(self):
        # setting an empty array of import_id_fields will mean
        # that 'params' is never set
        self.resource._meta.import_id_fields = []
        instance_loader = instance_loaders.ModelInstanceLoader(self.resource)
        self.assertIsNone(instance_loader.get_instance([]))


class CachedInstanceLoaderTest(TestCase):
    def setUp(self):
        self.resource = resources.modelresource_factory(Book)()
        self.dataset = tablib.Dataset(headers=["id", "name", "author_email"])
        self.book = Book.objects.create(name="Some book")
        self.book2 = Book.objects.create(name="Some other book")
        row = [str(self.book.pk), "Some book", "test@example.com"]
        self.dataset.append(row)
        self.instance_loader = instance_loaders.CachedInstanceLoader(
            self.resource, self.dataset
        )

    def test_all_instances(self):
        self.assertTrue(self.instance_loader.all_instances)
        self.assertEqual(len(self.instance_loader.all_instances), 1)
        self.assertEqual(list(self.instance_loader.all_instances), [self.book.pk])

    def test_get_instance(self):
        obj = self.instance_loader.get_instance(self.dataset.dict[0])
        self.assertEqual(obj, self.book)


class CachedInstanceLoaderWithAbsentImportIdFieldTest(TestCase):
    """Ensure that the cache is empty when the PK field is absent
    in the inbound dataset.
    """

    def setUp(self):
        self.resource = resources.modelresource_factory(Book)()
        self.dataset = tablib.Dataset(headers=["name", "author_email"])
        self.book = Book.objects.create(name="Some book")
        self.book2 = Book.objects.create(name="Some other book")
        row = ["Some book", "test@example.com"]
        self.dataset.append(row)
        self.instance_loader = instance_loaders.CachedInstanceLoader(
            self.resource, self.dataset
        )

    def test_all_instances(self):
        self.assertEqual(self.instance_loader.all_instances, {})
        self.assertEqual(len(self.instance_loader.all_instances), 0)

    def test_get_instance(self):
        obj = self.instance_loader.get_instance(self.dataset.dict[0])
        self.assertEqual(obj, None)


class CachedInstanceLoaderDuplicateImportIdTest(TestCase):
    """When the import id matches more than one row, ``CachedInstanceLoader``
    must raise ``MultipleObjectsReturned`` instead of silently returning one of
    them, consistent with ``ModelInstanceLoader`` (#2162).
    """

    def setUp(self):
        self.resource = resources.modelresource_factory(Book)()
        self.resource._meta.import_id_fields = ["name"]
        self.dataset = tablib.Dataset(headers=["id", "name", "author_email"])
        # Two existing rows share the same import id ("name").
        Book.objects.create(name="Dup")
        Book.objects.create(name="Dup")
        self.dataset.append(["", "Dup", "test@example.com"])

    def test_cached_loader_raises_for_duplicate_import_id(self):
        instance_loader = instance_loaders.CachedInstanceLoader(
            self.resource, self.dataset
        )
        with self.assertRaisesMessage(
            Book.MultipleObjectsReturned,
            "CachedInstanceLoader found multiple Book objects for import id "
            "field 'name'.",
        ) as cm:
            instance_loader.get_instance(self.dataset.dict[0])
        # The user-supplied import id value must not leak into the message: it
        # could otherwise end up in logs that render it unescaped. Only the
        # configured field name (not the row value) is reported.
        self.assertNotIn("Dup", str(cm.exception))

    def test_cached_loader_returns_unique_import_id_match(self):
        book = Book.objects.create(name="Unique")
        dataset = tablib.Dataset(headers=["id", "name", "author_email"])
        dataset.append(["", "Unique", "test@example.com"])
        instance_loader = instance_loaders.CachedInstanceLoader(self.resource, dataset)

        self.assertEqual(instance_loader.get_instance(dataset.dict[0]), book)

    def test_model_loader_raises_for_duplicate_import_id(self):
        # Documents the behavior that CachedInstanceLoader is made consistent
        # with: the uncached loader already raises here.
        instance_loader = instance_loaders.ModelInstanceLoader(
            self.resource, self.dataset
        )
        with self.assertRaises(Book.MultipleObjectsReturned):
            instance_loader.get_instance(self.dataset.dict[0])


class CachedInstanceLoaderCompositeImportIdTest(TestCase):
    class AuthorResource(resources.ModelResource):
        class Meta:
            model = Author
            fields = ("name", "resource", "birthday")
            import_id_fields = ("name", "resource")
            instance_loader_class = instance_loaders.CachedInstanceLoader

    def setUp(self):
        self.a = Author.objects.create(name="A", resource=7)
        self.b = Author.objects.create(name="B", resource=7)
        self.c1 = Author.objects.create(name="C", resource=7)
        self.c2 = Author.objects.create(name="C", resource=7)
        self.resource = self.AuthorResource()
        self.dataset = tablib.Dataset(headers=["name", "resource", "birthday"])
        self.dataset.append(["B", "007", "2024-02-01 00:00:00"])
        self.dataset.append(["A", "7", "2024-03-01 00:00:00"])
        self.dataset.append(["C", "007", "2024-04-01 00:00:00"])

    def test_composite_key_uses_cleaned_field_values(self):
        instance_loader = instance_loaders.CachedInstanceLoader(
            self.resource, self.dataset
        )

        self.assertEqual(instance_loader.get_instance(self.dataset.dict[0]), self.b)
        self.assertEqual(instance_loader.get_instance(self.dataset.dict[1]), self.a)
        self.assertEqual(len(instance_loader.all_instances), 3)
        self.assertEqual(instance_loader._duplicate_ids, {("C", 7)})

    def test_duplicate_composite_key_keeps_row_position(self):
        result = self.resource.import_data(self.dataset, use_transactions=False)

        self.assertEqual(result.rows[0].import_type, RowResult.IMPORT_TYPE_UPDATE)
        self.assertEqual(result.rows[1].import_type, RowResult.IMPORT_TYPE_UPDATE)
        self.assertEqual(result.rows[2].import_type, RowResult.IMPORT_TYPE_ERROR)
        self.assertIsInstance(
            result.rows[2].errors[0].error, Author.MultipleObjectsReturned
        )
        self.assertEqual(result.rows[2].errors[0].number, 3)

        self.a.refresh_from_db()
        self.b.refresh_from_db()
        self.assertEqual(self.a.birthday, datetime(2024, 3, 1))
        self.assertEqual(self.b.birthday, datetime(2024, 2, 1))

        # The duplicate key must not update either of the ambiguous instances.
        self.c1.refresh_from_db()
        self.c2.refresh_from_db()
        self.assertNotEqual(self.c1.birthday, datetime(2024, 4, 1))
        self.assertNotEqual(self.c2.birthday, datetime(2024, 4, 1))
