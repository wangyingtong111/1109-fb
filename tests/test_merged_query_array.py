from django.http import QueryDict
from django.test import TestCase

from django_filters.filters import (
    CharFilter,
    ModelMultipleChoiceFilter,
    MultipleChoiceFilter,
    QueryArrayMergedMultipleChoiceFilter,
)
from django_filters.filterset import FilterSet
from django_filters.widgets import CSVWidget, QueryArrayMergedWidget

from .models import Book, CatalogItem


class CatalogFilterSet(FilterSet):
    topic = QueryArrayMergedMultipleChoiceFilter(
        choices=CatalogItem.TOPIC_CHOICES
    )

    class Meta:
        model = CatalogItem
        fields = ["topic"]


class QueryArrayMergedFilterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.map_item = CatalogItem.objects.create(title="map item", topic="map")
        cls.road_item = CatalogItem.objects.create(title="road item", topic="road")
        cls.culture_item = CatalogItem.objects.create(
            title="culture item", topic="culture,arts"
        )

    def test_interleaved_keys_merge_in_request_order(self):
        query_string = "topic=map&topic[]=road&topic=map&topic=culture%2Carts"

        filterset = CatalogFilterSet(
            data=QueryDict(query_string), query_string=query_string
        )

        self.assertTrue(filterset.is_valid(), filterset.errors)
        self.assertEqual(
            filterset.form.cleaned_data["topic"],
            ["map", "road", "culture,arts"],
        )
        self.assertQuerySetEqual(
            filterset.qs.order_by("title"),
            ["culture item", "map item", "road item"],
            lambda item: item.title,
        )

    def test_merged_value_echoes_and_roundtrips_with_boundary_intact(self):
        query_string = "topic=map&topic=culture%2Carts"
        filterset = CatalogFilterSet(
            data=QueryDict(query_string), query_string=query_string
        )
        self.assertTrue(filterset.is_valid(), filterset.errors)

        # echo keeps each selection in its own input; no CSV collapsing
        html = str(filterset.form["topic"])
        self.assertIn('name="topic" value="map"', html)
        self.assertIn('name="topic" value="culture,arts"', html)
        self.assertNotIn('value="map,culture,arts"', html)

        # rebuilding the next request from the echoed values keeps the same
        # selections, first-seen order and filtered records
        rebound = QueryDict(mutable=True)
        for value in filterset.form["topic"].value():
            rebound.appendlist("topic", value)

        roundtrip = CatalogFilterSet(
            data=rebound, query_string=rebound.urlencode()
        )
        self.assertTrue(roundtrip.is_valid(), roundtrip.errors)
        self.assertEqual(
            roundtrip.form.cleaned_data["topic"], ["map", "culture,arts"]
        )
        self.assertQuerySetEqual(
            roundtrip.qs.order_by("title"),
            ["culture item", "map item"],
            lambda item: item.title,
        )

    def test_mixed_keys_without_query_string_raise_field_error(self):
        filterset = CatalogFilterSet(
            data=QueryDict("topic=map&topic[]=road")
        )

        self.assertFalse(filterset.is_valid())
        self.assertIn("topic", filterset.errors)
        self.assertEqual(
            filterset.errors["topic"].data[0].code, "ambiguous_order"
        )
        # the field must still render while carrying an error
        self.assertEqual(filterset.form["topic"].value(), ["map", "road"])

    def test_inconsistent_bound_data_raises_field_error(self):
        # the caller dropped "culture,arts" from the bound data, but the raw
        # request still contains it: the dropped value must not be requeried
        query_string = "topic=map&topic[]=road&topic=culture%2Carts"
        bound = QueryDict("topic=map&topic[]=road")

        filterset = CatalogFilterSet(
            data=bound, query_string=query_string
        )

        self.assertFalse(filterset.is_valid())
        self.assertIn("topic", filterset.errors)
        self.assertEqual(
            filterset.errors["topic"].data[0].code, "mismatched_values"
        )

    def test_consistent_bound_data_with_different_grouping_is_accepted(self):
        query_string = "topic=map&topic[]=road&topic=map"
        # identical selections, only the key grouping differs
        bound = QueryDict("topic[]=map&topic=road&topic[]=map")

        filterset = CatalogFilterSet(
            data=bound, query_string=query_string
        )

        self.assertTrue(filterset.is_valid(), filterset.errors)
        self.assertEqual(filterset.form.cleaned_data["topic"], ["map", "road"])

    def test_unknown_option_is_an_explicit_field_error(self):
        filterset = CatalogFilterSet(
            data=QueryDict("topic=map&topic=nope")
        )

        self.assertFalse(filterset.is_valid())
        self.assertIn("topic", filterset.errors)
        self.assertIn("nope", str(filterset.errors["topic"].data[0]))
        self.assertEqual(
            filterset.errors["topic"].data[0].code, "invalid_choice"
        )
        # the failure is explicit and raised before any topic filtering runs;
        # it never silently collapses into an unfiltered catalog
        self.assertNotIn("topic", filterset.form.cleaned_data)
        self.assertEqual(filterset.qs.count(), CatalogItem.objects.count())

    def test_single_notation_keeps_same_name_first_seen_order(self):
        filterset = CatalogFilterSet(
            data=QueryDict("topic=road&topic=map&topic=road")
        )

        self.assertTrue(filterset.is_valid(), filterset.errors)
        self.assertEqual(
            filterset.form.cleaned_data["topic"], ["road", "map"]
        )
        self.assertQuerySetEqual(
            filterset.qs.order_by("title"),
            ["map item", "road item"],
            lambda item: item.title,
        )

    def test_array_only_notation_keeps_request_order(self):
        filterset = CatalogFilterSet(
            data=QueryDict("topic[]=culture%2Carts&topic[]=map")
        )

        self.assertTrue(filterset.is_valid(), filterset.errors)
        self.assertEqual(
            filterset.form.cleaned_data["topic"], ["culture,arts", "map"]
        )

    def test_prefixed_form_merges_using_html_name(self):
        query_string = "p-topic=map&p-topic[]=road&p-topic=culture%2Carts"
        filterset = CatalogFilterSet(
            data=QueryDict(query_string),
            query_string=query_string,
            prefix="p",
        )

        self.assertTrue(filterset.is_valid(), filterset.errors)
        self.assertEqual(
            filterset.form.cleaned_data["topic"],
            ["map", "road", "culture,arts"],
        )

    def test_plain_dict_binding_with_single_key_keeps_list_order(self):
        filterset = CatalogFilterSet(
            data={"topic": ["road", "map", "road"]}
        )

        self.assertTrue(filterset.is_valid(), filterset.errors)
        self.assertEqual(
            filterset.form.cleaned_data["topic"], ["road", "map"]
        )

    def test_plain_dict_binding_with_both_keys_is_ambiguous(self):
        filterset = CatalogFilterSet(
            data={"topic": ["map"], "topic[]": ["road"]}
        )

        self.assertFalse(filterset.is_valid())
        self.assertEqual(
            filterset.errors["topic"].data[0].code, "ambiguous_order"
        )

    def test_query_string_requires_querydict_bound_data(self):
        with self.assertRaises(TypeError):
            CatalogFilterSet(
                data={"topic": ["map"]}, query_string="topic=map"
            )

    def test_value_present_in_raw_request_but_absent_from_bound_data_errors(self):
        filterset = CatalogFilterSet(
            data=QueryDict("topic=map"),
            query_string="topic=map&topic[]=road",
        )

        self.assertFalse(filterset.is_valid())
        self.assertEqual(
            filterset.errors["topic"].data[0].code, "mismatched_values"
        )

    def test_empty_values_clean_to_no_filter(self):
        filterset = CatalogFilterSet(
            data=QueryDict("topic=&topic[]=")
        )

        self.assertTrue(filterset.is_valid(), filterset.errors)
        self.assertEqual(filterset.form.cleaned_data["topic"], [])
        self.assertEqual(filterset.qs.count(), 3)

    def test_repeated_binding_uses_each_own_input(self):
        first = CatalogFilterSet(data=QueryDict("topic=map"))
        self.assertTrue(first.is_valid(), first.errors)
        self.assertEqual(first.form.cleaned_data["topic"], ["map"])

        second = CatalogFilterSet(data=QueryDict("topic=road"))
        self.assertTrue(second.is_valid(), second.errors)
        self.assertEqual(second.form.cleaned_data["topic"], ["road"])

    def test_legacy_csv_entry_keeps_splitting_behavior(self):
        class PlainCsvFilterSet(FilterSet):
            topic = MultipleChoiceFilter(
                field_name="topic",
                choices=CatalogItem.TOPIC_CHOICES,
                widget=CSVWidget(),
            )

            class Meta:
                model = CatalogItem
                fields = ["topic"]

        filterset = PlainCsvFilterSet(data=QueryDict("topic=map,road"))
        self.assertTrue(filterset.is_valid(), filterset.errors)
        self.assertEqual(
            filterset.form.cleaned_data["topic"], ["map", "road"]
        )

    def test_conjoined_behavior_is_unchanged(self):
        class ConjoinedFilterSet(FilterSet):
            topic = QueryArrayMergedMultipleChoiceFilter(
                choices=CatalogItem.TOPIC_CHOICES, conjoined=True
            )

            class Meta:
                model = CatalogItem
                fields = ["topic"]

        filterset = ConjoinedFilterSet(
            data=QueryDict("topic=map&topic=road")
        )
        self.assertTrue(filterset.is_valid(), filterset.errors)
        self.assertEqual(filterset.qs.count(), 0)

        single = ConjoinedFilterSet(data=QueryDict("topic=map"))
        self.assertTrue(single.is_valid(), single.errors)
        self.assertQuerySetEqual(
            single.qs, ["map item"], lambda item: item.title
        )

    def test_other_filter_fields_keep_working_alongside_merge(self):
        CatalogItem.objects.create(title="another map", topic="map")

        class CombinedFilterSet(FilterSet):
            topic = QueryArrayMergedMultipleChoiceFilter(
                choices=CatalogItem.TOPIC_CHOICES
            )
            title = CharFilter(field_name="title", lookup_expr="contains")

            class Meta:
                model = CatalogItem
                fields = ["topic", "title"]

        filterset = CombinedFilterSet(
            data=QueryDict("topic=map&title=another")
        )

        self.assertTrue(filterset.is_valid(), filterset.errors)
        self.assertEqual(filterset.form.cleaned_data["topic"], ["map"])
        self.assertQuerySetEqual(
            filterset.qs,
            ["another map"],
            lambda item: item.title,
        )

    def test_omitted_field_is_not_marked_as_submitted(self):
        widget = CatalogFilterSet.base_filters["topic"].field.widget
        self.assertTrue(
            widget.value_omitted_from_data(QueryDict("other=1"), {}, "topic")
        )
        self.assertFalse(
            widget.value_omitted_from_data(
                QueryDict("topic[]=map"), {}, "topic"
            )
        )

    def test_widget_composes_with_model_multiple_choice_filter(self):
        first = Book.objects.create(
            title="first", price="1.00", average_rating=1.0
        )
        second = Book.objects.create(
            title="second", price="2.00", average_rating=2.0
        )

        class BookFilterSet(FilterSet):
            title = ModelMultipleChoiceFilter(
                field_name="title",
                queryset=Book.objects.all(),
                to_field_name="title",
                widget=QueryArrayMergedWidget(),
            )

            class Meta:
                model = Book
                fields = ["title"]

        filterset = BookFilterSet(
            data=QueryDict("title=second&title=first")
        )

        self.assertTrue(filterset.is_valid(), filterset.errors)
        self.assertCountEqual(
            filterset.form.cleaned_data["title"], [second, first]
        )
        self.assertQuerySetEqual(
            filterset.qs.order_by("title"),
            ["first", "second"],
            lambda book: book.title,
        )
