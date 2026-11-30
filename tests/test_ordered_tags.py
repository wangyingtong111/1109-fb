from unittest import mock

from django.db.models.query import QuerySet
from django.test import TestCase

from taggit.models import Tag, TaggedItem

from .models import (
    DirectOrderedFood,
    DirectOrderedTaggedItem,
    OrderedFood,
    OrderedTaggedItem,
    TestModel,
)


class OrderedTagsTestCase(TestCase):
    food_model = OrderedFood
    through_model = OrderedTaggedItem

    def _through_rows(self, obj):
        return list(
            self.through_model._default_manager.filter(
                **self.through_model.lookup_kwargs(obj)
            )
            .order_by("_order")
            .values("pk", "tag__name", "_order", "weight")
        )

    def test_manager_detects_order_column(self):
        obj = self.food_model.objects.create(name="pear")
        self.assertTrue(obj.tags._is_ordered)

    def test_reorder_keeps_through_pk_and_extra_data(self):
        obj = self.food_model.objects.create(name="pear")
        obj.tags.add("blue", through_defaults={"weight": 2})
        obj.tags.add("green", through_defaults={"weight": 1})

        before = self._through_rows(obj)
        self.assertEqual([row["tag__name"] for row in before], ["blue", "green"])
        pks_before = {row["tag__name"]: row["pk"] for row in before}

        obj.tags.set(["green", "blue"])

        after = self._through_rows(obj)
        pks_after = {row["tag__name"]: row["pk"] for row in after}
        self.assertEqual(pks_before, pks_after)
        self.assertEqual(
            [row["tag__name"] for row in after], ["green", "blue"]
        )
        # The stored column, not insertion order, drives the read ordering.
        self.assertEqual([row["_order"] for row in after], [0, 1])
        # Editable through data is untouched.
        weights = {row["tag__name"]: row["weight"] for row in after}
        self.assertEqual(weights, {"green": 1, "blue": 2})
        self.assertEqual(
            list(obj.tags.values_list("name", flat=True)),
            ["green", "blue"],
        )

    def test_mixed_set_dedupes_creates_and_removes(self):
        obj = self.food_model.objects.create(name="pear")
        obj.tags.add("blue", through_defaults={"weight": 2})
        obj.tags.add("green", through_defaults={"weight": 1})
        blue_pk = self.through_model._default_manager.get(
            tag__name="blue", **self.through_model.lookup_kwargs(obj)
        ).pk

        other = self.food_model.objects.create(name="apple")
        other.tags.add("green", "blue")

        obj.tags.set(
            ["blue", "new", "blue"], through_defaults={"weight": 7}
        )

        rows = self._through_rows(obj)
        self.assertEqual([row["tag__name"] for row in rows], ["blue", "new"])
        blue_row = next(row for row in rows if row["tag__name"] == "blue")
        new_row = next(row for row in rows if row["tag__name"] == "new")
        # The surviving through row is not recreated and keeps its data.
        self.assertEqual(blue_row["pk"], blue_pk)
        self.assertEqual(blue_row["weight"], 2)
        # Newly created relations receive the custom default fields.
        self.assertEqual(new_row["weight"], 7)
        self.assertFalse(
            self.through_model._default_manager.filter(
                tag__name="green",
                **self.through_model.lookup_kwargs(obj),
            ).exists()
        )
        # Other objects sharing the same tags keep their own ordering.
        self.assertEqual(
            list(other.tags.values_list("name", flat=True)),
            ["green", "blue"],
        )

    def test_add_appends_at_the_next_position(self):
        obj = self.food_model.objects.create(name="pear")
        obj.tags.add("a", "b")
        obj.tags.add("c")

        self.assertEqual(
            list(obj.tags.values_list("name", flat=True)),
            ["a", "b", "c"],
        )
        self.assertEqual(
            list(
                self.through_model._default_manager.filter(
                    **self.through_model.lookup_kwargs(obj)
                ).values_list("_order", flat=True)
            ),
            [0, 1, 2],
        )

    def test_explicit_order_in_through_defaults_is_respected(self):
        obj = self.food_model.objects.create(name="pear")
        obj.tags.add("a", through_defaults={"_order": 10, "weight": 3})
        row = self.through_model._default_manager.get(
            **self.through_model.lookup_kwargs(obj)
        )
        self.assertEqual(row._order, 10)
        self.assertEqual(row.weight, 3)

    def test_swap_does_not_violate_unique_position_constraint(self):
        obj = self.food_model.objects.create(name="pear")
        obj.tags.add("a", "b")
        obj.tags.set(["b", "a"])
        self.assertEqual(
            list(obj.tags.values_list("name", flat=True)), ["b", "a"]
        )
        self.assertEqual(
            list(
                self.through_model._default_manager.filter(
                    **self.through_model.lookup_kwargs(obj)
                ).order_by("_order").values_list("_order", flat=True)
            ),
            [0, 1],
        )

    def test_failed_write_rolls_back_the_whole_reorder(self):
        obj = self.food_model.objects.create(name="pear")
        obj.tags.add("blue", through_defaults={"weight": 2})
        obj.tags.add("green", through_defaults={"weight": 1})
        snapshot = self._through_rows(obj)

        real_bulk_update = QuerySet.bulk_update
        calls = {"count": 0}

        def failing_bulk_update(self, objs, fields, **kwargs):
            calls["count"] += 1
            if calls["count"] == 2:
                raise RuntimeError("failing halfway through the reorder")
            return real_bulk_update(self, objs, fields, **kwargs)

        with mock.patch.object(
            QuerySet, "bulk_update", failing_bulk_update
        ):
            with self.assertRaises(RuntimeError):
                obj.tags.set(["green", "blue"])

        self.assertEqual(self._through_rows(obj), snapshot)
        self.assertEqual(
            list(obj.tags.values_list("name", flat=True)),
            ["blue", "green"],
        )

    def test_ordering_under_prefetch_and_single_load(self):
        first = self.food_model.objects.create(name="pear")
        second = self.food_model.objects.create(name="apple")
        first.tags.add("a", "b", "c")
        second.tags.add("c", "a")
        first.tags.set(["c", "a", "b"])

        prefetched = list(
            self.food_model.objects.prefetch_related("tags")
            .order_by("pk")
        )
        self.assertEqual(
            [tag.name for tag in prefetched[0].tags.all()],
            ["c", "a", "b"],
        )
        self.assertEqual(
            [tag.name for tag in prefetched[1].tags.all()],
            ["c", "a"],
        )

        single = self.food_model.objects.get(pk=first.pk)
        self.assertEqual(
            [tag.name for tag in single.tags.all()],
            ["c", "a", "b"],
        )

    def test_relation_lookups_keep_working(self):
        obj = self.food_model.objects.create(name="pear")
        obj.tags.add("red", "green")
        obj.tags.set(["green", "red"])

        self.assertTrue(self.food_model.objects.filter(tags__name="red").exists())
        self.assertEqual(Tag.objects.get(name="red").name, "red")
        self.assertEqual(
            list(
                self.food_model.objects.filter(tags__name="green")
                .values_list("name", flat=True)
            ),
            ["pear"],
        )

    def test_value_from_object_uses_stored_order(self):
        obj = self.food_model.objects.create(name="pear")
        obj.tags.add("a", "b")
        obj.tags.set(["b", "a"])
        field = self.food_model._meta.get_field("tags")
        self.assertEqual(
            [tag.name for tag in field.value_from_object(obj)],
            ["b", "a"],
        )


class DirectOrderedTagsTestCase(OrderedTagsTestCase):
    food_model = DirectOrderedFood
    through_model = DirectOrderedTaggedItem


class UnorderedModelKeepsLegacyBehaviorTestCase(TestCase):
    def test_order_column_is_not_detected(self):
        obj = TestModel.objects.create()
        self.assertFalse(obj.tags._is_ordered)

    def test_legacy_creation_order_reading_is_unchanged(self):
        obj = TestModel.objects.create()
        obj.tags.add("blue", "green")
        # Without an explicit position column the through PK ordering applies.
        self.assertEqual(
            list(obj.tags.values_list("name", flat=True)),
            ["blue", "green"],
        )
        obj.tags.set(["green", "blue"])
        # No through rows are recreated for tags that were already present.
        rows = list(
            TaggedItem.objects.filter(
                **TaggedItem.lookup_kwargs(obj)
            ).order_by("pk")
        )
        self.assertEqual([row.tag.name for row in rows], ["blue", "green"])
