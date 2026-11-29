from django.core.management import call_command
from django.db.models.fields.related import ManyToOneRel
from django.test import TestCase

from taggit.models import Tag
from tests.models import DirectFood, Food, HousePet, MultipleTags


class RemoveOrphanedTagsTests(TestCase):
    def setUp(self):
        # Create some tags, some orphaned and some not
        self.orphan_tag1 = Tag.objects.create(name="Orphan1")
        self.orphan_tag2 = Tag.objects.create(name="Orphan2")
        self.used_tag = Tag.objects.create(name="Used")

        # Create instances of Food and HousePet and tag them
        self.food_item = Food.objects.create(name="Apple")
        self.pet_item = HousePet.objects.create(name="Fido")

        self.food_item.tags.add(self.used_tag)
        self.pet_item.tags.add(self.used_tag)

    def test_remove_orphaned_tags(self):
        # Ensure the setup is correct
        self.assertEqual(Tag.objects.count(), 3)
        self.assertEqual(Tag.objects.filter(taggit_taggeditem_items=None).count(), 2)

        # Call the management command to remove orphaned tags
        call_command("remove_orphaned_tags")

        # Check the count of tags after running the command
        self.assertEqual(Tag.objects.count(), 1)
        self.assertEqual(Tag.objects.filter(taggit_taggeditem_items=None).count(), 0)

        # Ensure that the used tag still exists
        self.assertTrue(Tag.objects.filter(name="Used").exists())
        self.assertFalse(Tag.objects.filter(name="Orphan1").exists())
        self.assertFalse(Tag.objects.filter(name="Orphan2").exists())

    def test_no_orphaned_tags(self):
        # Ensure the setup is correct
        self.assertEqual(Tag.objects.count(), 3)
        self.assertEqual(Tag.objects.filter(taggit_taggeditem_items=None).count(), 2)

        # Add used_tag to food_item to make no tags orphaned
        self.food_item.tags.add(self.orphan_tag1)
        self.food_item.tags.add(self.orphan_tag2)

        # Call the management command to remove orphaned tags
        call_command("remove_orphaned_tags")

        # Check the count of tags after running the command
        self.assertEqual(Tag.objects.count(), 3)
        self.assertEqual(Tag.objects.filter(taggit_taggeditem_items=None).count(), 0)

        # Ensure all tags still exist
        self.assertTrue(Tag.objects.filter(name="Used").exists())
        self.assertTrue(Tag.objects.filter(name="Orphan1").exists())
        self.assertTrue(Tag.objects.filter(name="Orphan2").exists())

    def test_tags_used_only_through_custom_through_are_not_orphaned(self):
        # Tags referenced exclusively through a custom through model (not the
        # default TaggedItem) must not be treated as orphaned.
        custom_tag = Tag.objects.create(name="CustomThrough")
        DirectFood.objects.create(name="Carrot").tags.add(custom_tag)

        self.assertNotIn(custom_tag, list(Tag.objects.orphaned()))

        call_command("remove_orphaned_tags")

        # The two default-relation orphans are removed, but the tag kept alive
        # by the custom relation survives.
        self.assertTrue(Tag.objects.filter(name="CustomThrough").exists())
        self.assertFalse(Tag.objects.filter(name="Orphan1").exists())
        self.assertFalse(Tag.objects.filter(name="Orphan2").exists())

    def test_tag_used_by_several_relations_is_listed_once(self):
        # A single tag referenced through more than one through model must be
        # considered in use and must never produce duplicated rows.
        shared_tag = Tag.objects.create(name="Shared")
        multi = MultipleTags.objects.create()
        multi.tags1.add(shared_tag)
        multi.tags2.add(shared_tag)

        orphaned_ids = list(Tag.objects.orphaned().values_list("pk", flat=True))
        self.assertEqual(len(orphaned_ids), len(set(orphaned_ids)))
        self.assertNotIn(shared_tag.pk, orphaned_ids)

        call_command("remove_orphaned_tags")
        self.assertTrue(Tag.objects.filter(name="Shared").exists())

    def test_only_fully_idle_tags_are_orphaned(self):
        # The new rule reports exactly the tags without any connection, while
        # linked tags can be inspected for which relation actually uses them.
        default_tag = Tag.objects.create(name="DefaultLink")
        Food.objects.create(name="Pear").tags.add(default_tag)
        custom_tag = Tag.objects.create(name="CustomLink")
        DirectFood.objects.create(name="Plum").tags.add(custom_tag)
        idle_tag = Tag.objects.create(name="FullyIdle")

        orphaned = list(Tag.objects.orphaned().values_list("name", flat=True))
        self.assertEqual(set(orphaned), {"Orphan1", "Orphan2", "FullyIdle"})

        reverse_relations = [
            relation
            for relation in Tag._meta.related_objects
            if isinstance(relation, ManyToOneRel)
        ]

        def linked_through_models(tag):
            return {
                relation.related_model.__name__
                for relation in reverse_relations
                if getattr(tag, relation.get_accessor_name()).exists()
            }

        self.assertEqual(linked_through_models(default_tag), {"TaggedItem"})
        self.assertEqual(linked_through_models(custom_tag), {"TaggedFood"})
        self.assertEqual(linked_through_models(idle_tag), set())
