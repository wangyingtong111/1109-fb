from unittest.mock import patch

from django.db import IntegrityError
from django.test import TestCase

from taggit.models import Tag
from tests.models import TenantTag


class AutoSlugLimitTestCase(TestCase):
    slug_max_length = Tag._meta.get_field("slug").max_length

    def candidate(self, base, suffix):
        suffix = "_%d" % suffix
        return base[: self.slug_max_length - len(suffix)] + suffix

    def test_uses_next_suffix_after_existing_candidates(self):
        base = "a" * self.slug_max_length
        Tag.objects.create(name="base", slug=base)
        for i in range(1, 10):
            Tag.objects.create(name="occupied-%d" % i, slug=self.candidate(base, i))

        first = Tag.objects.create(name="A" * self.slug_max_length)
        second = Tag.objects.create(name="a" * self.slug_max_length)

        self.assertEqual(first.slug, self.candidate(base, 10))
        self.assertEqual(second.slug, self.candidate(base, 11))
        self.assertNotEqual(first.slug, second.slug)
        self.assertLessEqual(len(first.slug), self.slug_max_length)
        self.assertLessEqual(len(second.slug), self.slug_max_length)
        self.assertEqual(Tag.objects.get(slug=first.slug), first)
        self.assertEqual(Tag.objects.get(slug=second.slug), second)

    def test_retries_in_outer_transaction_after_candidate_is_stolen(self):
        base = "b" * self.slug_max_length
        Tag.objects.create(name="base", slug=base)
        for i in range(1, 10):
            Tag.objects.create(name="occupied-%d" % i, slug=self.candidate(base, i))

        tag = Tag(name="B" * self.slug_max_length)
        original_slug_is_taken = Tag._slug_is_taken

        def steal_candidate(instance, slug, using):
            if instance is tag and slug == self.candidate(base, 10):
                Tag.objects.create(name="racer", slug=slug)
                return False
            return original_slug_is_taken(instance, slug, using)

        with patch.object(Tag, "_slug_is_taken", new=steal_candidate):
            tag.save()

        racer = Tag.objects.get(name="racer")
        self.assertEqual(racer.slug, self.candidate(base, 10))
        self.assertEqual(tag.slug, self.candidate(base, 11))
        self.assertEqual(Tag.objects.get(slug=tag.slug), tag)

    def test_non_slug_unique_error_is_not_treated_as_slug_conflict(self):
        TenantTag.objects.create(name="duplicate", tenant_id=1, slug="explicit")

        with patch.object(TenantTag, "_slug_with_index") as slug_with_index:
            with self.assertRaises(IntegrityError):
                TenantTag.objects.create(name="duplicate", tenant_id=1)

        slug_with_index.assert_not_called()

    def test_explicit_slug_is_left_alone_on_conflict(self):
        Tag.objects.create(name="first", slug="fixed")
        tag = Tag(name="second", slug="fixed")

        with self.assertRaises(IntegrityError):
            tag.save()

        self.assertEqual(tag.slug, "fixed")
