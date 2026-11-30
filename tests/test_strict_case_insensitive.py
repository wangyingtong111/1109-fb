from django.test import TestCase, override_settings

from taggit.exceptions import AmbiguousTagError
from taggit.models import Tag, TaggedItem
from tests.models import Food, TenantModel, TenantTag


@override_settings(
    TAGGIT_CASE_INSENSITIVE=True,
    TAGGIT_CASE_INSENSITIVE_STRICT=True,
)
class StrictCaseInsensitiveResolutionTests(TestCase):
    def setUp(self):
        self.food = Food.objects.create(name="apple")
        self.alpha = Tag.objects.create(name="Alpha")
        self.upper_alpha = Tag.objects.create(name="ALPHA")

    def test_exact_input_wins_and_ambiguous_input_raises(self):
        self.food.tags.add("ALPHA")

        self.assertEqual(list(self.food.tags.all()), [self.upper_alpha])

        with self.assertRaises(AmbiguousTagError) as error:
            self.food.tags.add("aLpHa")

        self.assertEqual(error.exception.tag_input, "aLpHa")
        self.assertEqual(
            {tag.pk for tag in error.exception.candidates},
            {self.alpha.pk, self.upper_alpha.pk},
        )
        self.assertIn("aLpHa", str(error.exception))
        self.assertEqual(list(self.food.tags.all()), [self.upper_alpha])

    def test_batch_ambiguity_does_not_write_anything(self):
        self.food.tags.add(self.alpha)
        other = Tag.objects.create(name="Other")

        with self.assertRaises(AmbiguousTagError):
            self.food.tags.add("Brand new", other, "aLpHa")

        self.assertFalse(Tag.objects.filter(name="Brand new").exists())
        self.assertEqual(list(self.food.tags.all()), [self.alpha])
        self.assertEqual(
            TaggedItem.objects.filter(
                content_type__app_label="tests", object_id=self.food.pk
            ).count(),
            1,
        )

    def test_ambiguous_set_clear_does_not_clear_existing_tags(self):
        self.food.tags.add(self.alpha)

        with self.assertRaises(AmbiguousTagError):
            self.food.tags.set(["Brand new", self.upper_alpha, "aLpHa"], clear=True)

        self.assertFalse(Tag.objects.filter(name="Brand new").exists())
        self.assertEqual(list(self.food.tags.all()), [self.alpha])

    def test_single_case_insensitive_candidate_is_reused(self):
        solo = Tag.objects.create(name="Solo")

        self.food.tags.add("sOlO")

        self.assertEqual(list(self.food.tags.all()), [solo])
        self.assertEqual(Tag.objects.filter(name__iexact="solo").count(), 1)

    def test_missing_tag_is_created(self):
        self.food.tags.add("Brand new")

        created = Tag.objects.get(name="Brand new")
        self.assertEqual(list(self.food.tags.all()), [created])

    def test_duplicate_new_inputs_create_one_tag_and_relation(self):
        self.food.tags.add("Fresh", "fReSh")

        self.assertEqual(Tag.objects.filter(name__iexact="fresh").count(), 1)
        self.assertEqual(self.food.tags.count(), 1)

    def test_duplicate_existing_inputs_create_one_relation(self):
        self.food.tags.add("Alpha", "Alpha")

        self.assertEqual(list(self.food.tags.all()), [self.alpha])
        self.assertEqual(self.food.tags.count(), 1)

    @override_settings(TAGGIT_CASE_INSENSITIVE_STRICT=False)
    def test_non_strict_mode_keeps_earliest_candidate_fallback(self):
        self.food.tags.add("aLpHa")

        self.assertEqual(list(self.food.tags.all()), [self.alpha])

    @override_settings(
        TAGGIT_CASE_INSENSITIVE="strict",
        TAGGIT_CASE_INSENSITIVE_STRICT=False,
    )
    def test_strict_mode_can_be_selected_with_the_main_setting(self):
        self.food.tags.add("ALPHA")

        self.assertEqual(list(self.food.tags.all()), [self.upper_alpha])

    @override_settings(
        TAGGIT_CASE_INSENSITIVE=False,
        TAGGIT_CASE_INSENSITIVE_STRICT=True,
    )
    def test_strict_mode_setting_enables_case_insensitive_lookups(self):
        self.food.tags.add("ALPHA")

        self.assertEqual(list(self.food.tags.all()), [self.upper_alpha])

        with self.assertRaises(AmbiguousTagError):
            self.food.tags.add("AlPhA")


@override_settings(
    TAGGIT_CASE_INSENSITIVE=True,
    TAGGIT_CASE_INSENSITIVE_STRICT=True,
)
class StrictCaseInsensitiveScopeTests(TestCase):
    def setUp(self):
        self.tenant_1 = TenantModel.objects.create(name="tenant 1")

    def test_exact_and_candidates_use_the_same_tenant_scope(self):
        alpha = TenantTag.objects.create(name="Alpha", tenant_id=1)
        TenantTag.objects.create(name="ALPHA", tenant_id=2)

        self.tenant_1.tags.add("aLpHa", tag_kwargs={"tenant_id": 1})

        self.assertEqual(list(self.tenant_1.tags.all()), [alpha])
        self.assertEqual(TenantTag.objects.count(), 2)

    def test_out_of_scope_duplicates_do_not_make_an_ambiguous_match(self):
        local_upper = TenantTag.objects.create(name="ALPHA", tenant_id=1)
        TenantTag.objects.create(name="Alpha", tenant_id=2)

        self.tenant_1.tags.add("ALPHA", tag_kwargs={"tenant_id": 1})

        self.assertEqual(list(self.tenant_1.tags.all()), [local_upper])

    def test_ambiguous_candidates_are_limited_to_the_current_scope(self):
        local_alpha = TenantTag.objects.create(name="Alpha", tenant_id=1)
        local_upper = TenantTag.objects.create(name="ALPHA", tenant_id=1)
        TenantTag.objects.create(name="aLpHa", tenant_id=2)

        with self.assertRaises(AmbiguousTagError) as error:
            self.tenant_1.tags.add("aLpHa", tag_kwargs={"tenant_id": 1})

        self.assertEqual(
            {tag.pk for tag in error.exception.candidates},
            {local_alpha.pk, local_upper.pk},
        )

    def test_missing_tag_is_created_in_the_current_scope(self):
        self.tenant_1.tags.add("Brand new", tag_kwargs={"tenant_id": 1})

        created = TenantTag.objects.get(name="Brand new")
        self.assertEqual(created.tenant_id, 1)
        self.assertEqual(list(self.tenant_1.tags.all()), [created])
