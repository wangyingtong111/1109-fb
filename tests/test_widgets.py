from django.forms import NumberInput, Select, TextInput
from django.http import QueryDict
from django.test import TestCase
from django.utils.safestring import mark_safe

from django_filters.widgets import (
    BaseCSVWidget,
    BooleanWidget,
    CSVWidget,
    LinkWidget,
    LookupChoiceWidget,
    QueryArrayMergedWidget,
    QueryArrayWidget,
    RangeWidget,
    SuffixedMultiWidget,
)


class LookupTypeWidgetTests(TestCase):
    def test_widget_requires_field(self):
        with self.assertRaises(TypeError):
            LookupChoiceWidget()

    def test_widget_render(self):
        widgets = [TextInput(), Select(choices=(("a", "a"), ("b", "b")))]
        w = LookupChoiceWidget(widgets)
        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <input name="price" type="text" />
            <select name="price_lookup">
                <option value="a">a</option>
                <option value="b">b</option>
            </select>""",
        )

        self.assertHTMLEqual(
            w.render("price", None),
            """
            <input name="price" type="text" />
            <select name="price_lookup">
                <option value="a">a</option>
                <option value="b">b</option>
            </select>""",
        )

        self.assertHTMLEqual(
            w.render("price", ["2", "a"]),
            """
            <input name="price" type="text" value="2" />
            <select name="price_lookup">
                <option selected="selected" value="a">a</option>
                <option value="b">b</option>
            </select>""",
        )


class LinkWidgetTests(TestCase):
    def test_widget_without_choices(self):
        w = LinkWidget()
        self.assertEqual(len(w.choices), 0)
        self.assertHTMLEqual(w.render("price", ""), """<ul />""")

    def test_widget(self):
        choices = (
            ("test-val1", "test-label1"),
            ("test-val2", "test-label2"),
        )
        w = LinkWidget(choices=choices)
        self.assertEqual(len(w.choices), 2)
        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <ul>
                <li><a href="?price=test-val1">test-label1</a></li>
                <li><a href="?price=test-val2">test-label2</a></li>
            </ul>""",
        )

        self.assertHTMLEqual(
            w.render("price", None),
            """
            <ul>
                <li><a href="?price=test-val1">test-label1</a></li>
                <li><a href="?price=test-val2">test-label2</a></li>
            </ul>""",
        )

        self.assertHTMLEqual(
            w.render("price", "test-val1"),
            """
            <ul>
                <li><a class="selected"
                       href="?price=test-val1">test-label1</a></li>
                <li><a href="?price=test-val2">test-label2</a></li>
            </ul>""",
        )

    def test_widget_with_option_groups(self):
        choices = (
            (
                "Audio",
                (
                    ("vinyl", "Vinyl"),
                    ("cd", "CD"),
                ),
            ),
            (
                "Video",
                (
                    ("vhs", "VHS Tape"),
                    ("dvd", "DVD"),
                ),
            ),
            ("unknown", "Unknown"),
        )

        w = LinkWidget(choices=choices)
        self.assertHTMLEqual(
            w.render("media", ""),
            """
            <ul>
                <li><a href="?media=vinyl">Vinyl</a></li>
                <li><a href="?media=cd">CD</a></li>
                <li><a href="?media=vhs">VHS Tape</a></li>
                <li><a href="?media=dvd">DVD</a></li>
                <li><a href="?media=unknown">Unknown</a></li>
            </ul>""",
        )

    def test_widget_with_blank_choice(self):
        choices = (
            ("", "---------"),
            ("test-val1", "test-label1"),
            ("test-val2", "test-label2"),
        )

        w = LinkWidget(choices=choices)
        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <ul>
                <li><a class="selected" href="?price=">All</a></li>
                <li><a href="?price=test-val1">test-label1</a></li>
                <li><a href="?price=test-val2">test-label2</a></li>
            </ul>""",
        )

    def test_widget_with_empty_querydict(self):
        choices = (
            ("", "---------"),
            ("test-val1", "test-label1"),
            ("test-val2", "test-label2"),
        )

        w = LinkWidget(choices=choices)
        w.value_from_datadict(QueryDict(), {}, "price")
        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <ul>
                <li><a class="selected" href="?price=">All</a></li>
                <li><a href="?price=test-val1">test-label1</a></li>
                <li><a href="?price=test-val2">test-label2</a></li>
            </ul>""",
        )

    def test_widget_escapes_labels(self):
        choices = (
            ("test-val1", "<script>alert(1)</script>"),
            ("test-val2", mark_safe("<b>test-label2</b>")),
        )
        w = LinkWidget(choices=choices)
        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <ul>
                <li><a href="?price=test-val1">&lt;script&gt;alert(1)&lt;/script&gt;</a></li>
                <li><a href="?price=test-val2"><b>test-label2</b></a></li>
            </ul>""",
        )

    def test_widget_value_from_datadict(self):
        w = LinkWidget()
        data = {"price": "test-val1"}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, "test-val1")


class SuffixedMultiWidgetTests(TestCase):
    def test_assertions(self):
        # number of widgets must match suffixes
        with self.assertRaises(AssertionError):
            SuffixedMultiWidget(widgets=[BooleanWidget])

        # suffixes must be unique
        class W(SuffixedMultiWidget):
            suffixes = ["a", "a"]

        with self.assertRaises(AssertionError):
            W(widgets=[BooleanWidget, BooleanWidget])

        # should succeed
        class W(SuffixedMultiWidget):
            suffixes = ["a", "b"]

        W(widgets=[BooleanWidget, BooleanWidget])

    def test_render(self):
        class W(SuffixedMultiWidget):
            suffixes = ["min", "max"]

        w = W(widgets=[TextInput, TextInput])
        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <input name="price_min" type="text" />
            <input name="price_max" type="text" />
        """,
        )

        # blank suffix
        class W(SuffixedMultiWidget):
            suffixes = [None, "lookup"]

        w = W(widgets=[TextInput, TextInput])
        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <input name="price" type="text" />
            <input name="price_lookup" type="text" />
        """,
        )

    def test_value_from_datadict(self):
        class W(SuffixedMultiWidget):
            suffixes = ["min", "max"]

        w = W(widgets=[TextInput, TextInput])
        result = w.value_from_datadict(
            {
                "price_min": "1",
                "price_max": "2",
            },
            {},
            "price",
        )
        self.assertEqual(result, ["1", "2"])

        result = w.value_from_datadict({}, {}, "price")
        self.assertEqual(result, [None, None])

        # blank suffix
        class W(SuffixedMultiWidget):
            suffixes = ["", "lookup"]

        w = W(widgets=[TextInput, TextInput])
        result = w.value_from_datadict(
            {
                "price": "1",
                "price_lookup": "lt",
            },
            {},
            "price",
        )
        self.assertEqual(result, ["1", "lt"])

    def test_value_omitted_from_data(self):
        class A(SuffixedMultiWidget):
            suffixes = ["b"]

        a = A(widgets=[BooleanWidget])

        result = a.value_omitted_from_data([], None, "test")

        self.assertIsNotNone(result)

    def test_replace_name(self):
        class A(SuffixedMultiWidget):
            suffixes = ["test"]

        a = A(widgets=[None])

        output = '<div name="test123_0"></div>'
        index = 0
        q = a.replace_name(output, index)
        self.assertEqual(q, '<div name="test123_test"></div>')

    def test_decompress_value_none(self):
        class A(SuffixedMultiWidget):
            suffixes = [""]

        a = A(widgets=[None])
        self.assertEqual(a.decompress(None), [None, None])


class RangeWidgetTests(TestCase):
    def test_widget(self):
        w = RangeWidget()
        self.assertEqual(len(w.widgets), 2)
        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <input type="text" name="price_min" />
            -
            <input type="text" name="price_max" />""",
        )

        self.assertHTMLEqual(
            w.render("price", slice(5.99, 9.99)),
            """
            <input type="text" name="price_min" value="5.99" />
            -
            <input type="text" name="price_max" value="9.99" />""",
        )

    def test_widget_attributes(self):
        w = RangeWidget(attrs={"type": "date"})
        self.assertEqual(len(w.widgets), 2)
        self.assertHTMLEqual(
            w.render("date", ""),
            """
            <input type="date" name="date_min" />
            -
            <input type="date" name="date_max" />""",
        )


class BooleanWidgetTests(TestCase):
    def test_widget_render(self):
        w = BooleanWidget()
        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <select name="price">
                <option selected="selected" value="">Unknown</option>
                <option value="true">Yes</option>
                <option value="false">No</option>
            </select>""",
        )

    def test_widget_value_from_datadict(self):
        """ """
        w = BooleanWidget()

        trueActive = {"active": "true"}
        result = w.value_from_datadict(trueActive, {}, "active")
        self.assertEqual(result, True)

        falseActive = {"active": "false"}
        result = w.value_from_datadict(falseActive, {}, "active")
        self.assertEqual(result, False)

        result = w.value_from_datadict({}, {}, "active")
        self.assertEqual(result, None)


class BaseCSVWidgetTests(TestCase):
    def test_widget_render(self):
        class NumberCSVWidget(BaseCSVWidget, NumberInput):
            pass

        w = NumberCSVWidget(attrs={"test": "attr"})
        self.assertHTMLEqual(
            w.render("price", None),
            """
            <input type="number" test="attr" name="price" />""",
        )

        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <input type="number" test="attr" name="price" />""",
        )

        self.assertHTMLEqual(
            w.render("price", []),
            """
            <input type="number" test="attr" name="price" />""",
        )

        self.assertHTMLEqual(
            w.render("price", "1"),
            """
            <input type="number" test="attr" name="price" value="1" />""",
        )

        self.assertHTMLEqual(
            w.render("price", "1,2"),
            """
            <input type="number" test="attr" name="price" value="1,2" />""",
        )

        self.assertHTMLEqual(
            w.render("price", ["1", "2"]),
            """
            <input type="text" name="price" value="1,2" />""",
        )

        self.assertHTMLEqual(
            w.render("price", [1, 2]),
            """
            <input type="text" name="price" value="1,2" />""",
        )

    def test_widget_value_from_datadict(self):
        class NumberCSVWidget(BaseCSVWidget, NumberInput):
            pass

        w = NumberCSVWidget()
        data = {"price": None}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, None)

        data = {"price": "1"}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, ["1"])

        data = {"price": "1,2"}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, ["1", "2"])

        data = {"price": ["1", "2"]}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, ["1", "2"])

        data = {"price": "1,,2"}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, ["1", "", "2"])

        data = {"price": "1,"}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, ["1", ""])

        data = {"price": ","}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, ["", ""])

        data = {"price": ""}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, [])

        result = w.value_from_datadict({}, {}, "price")
        self.assertEqual(result, None)

    def test_surrogate_class(self):
        class ClassSurrogate(BaseCSVWidget, NumberInput):
            surrogate = NumberInput

        w = ClassSurrogate()
        self.assertIsInstance(w.surrogate, NumberInput)

    def test_surrogate_instance(self):
        class InstanceSurrogate(BaseCSVWidget, NumberInput):
            surrogate = NumberInput()

        w = InstanceSurrogate()
        self.assertIsInstance(w.surrogate, NumberInput)
        self.assertIsNot(InstanceSurrogate.surrogate, w.surrogate)  # deepcopied


class CSVWidgetTests(TestCase):
    def test_widget_render(self):
        w = CSVWidget(attrs={"test": "attr"})
        self.assertHTMLEqual(
            w.render("price", None),
            """
            <input type="text" test="attr" name="price" />""",
        )

        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <input type="text" test="attr" name="price" />""",
        )

        self.assertHTMLEqual(
            w.render("price", []),
            """
            <input type="text" test="attr" name="price" />""",
        )

        self.assertHTMLEqual(
            w.render("price", "1"),
            """
            <input type="text" test="attr" name="price" value="1" />""",
        )

        self.assertHTMLEqual(
            w.render("price", "1,2"),
            """
            <input type="text" test="attr" name="price" value="1,2" />""",
        )

        self.assertHTMLEqual(
            w.render("price", ["1", "2"]),
            """
            <input type="text" test="attr" name="price" value="1,2" />""",
        )

        self.assertHTMLEqual(
            w.render("price", [1, 2]),
            """
            <input type="text" test="attr" name="price" value="1,2" />""",
        )


class CSVSelectTests(TestCase):
    class CSVSelect(BaseCSVWidget, Select):
        pass

    def test_widget(self):
        w = self.CSVSelect(choices=((1, "a"), (2, "b")))
        self.assertHTMLEqual(
            w.render("price", None),
            """
            <select name="price">
                <option value="1">a</option>
                <option value="2">b</option>
            </select>
            """,
        )

        self.assertHTMLEqual(
            w.render("price", ""),
            """
            <select name="price">
                <option value="1">a</option>
                <option value="2">b</option>
            </select>
            """,
        )

        self.assertHTMLEqual(
            w.render("price", "1"),
            """
            <select name="price">
                <option selected="selected" value="1">a</option>
                <option value="2">b</option>
            </select>
            """,
        )

        self.assertHTMLEqual(
            w.render("price", "1,2"),
            """
            <select name="price">
                <option value="1">a</option>
                <option value="2">b</option>
            </select>
            """,
        )

        self.assertHTMLEqual(
            w.render("price", ["1", "2"]),
            """
            <input type="text" name="price" value="1,2" />""",
        )

        self.assertHTMLEqual(
            w.render("price", [1, 2]),
            """
            <input type="text" name="price" value="1,2" />""",
        )


class QueryArrayWidgetTests(TestCase):
    def test_widget_value_from_datadict(self):
        w = QueryArrayWidget()

        # Values can be provided as csv string: ?foo=bar,baz
        data = {"price": None}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, [])

        data = {"price": "1"}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, ["1"])

        data = {"price": "1,2"}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(sorted(result), ["1", "2"])

        data = {"price": "1,,2"}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(sorted(result), ["1", "2"])

        data = {"price": "1,"}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, ["1"])

        data = {"price": ","}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, [])

        data = {"price": ""}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, [])

        result = w.value_from_datadict({}, {}, "price")
        self.assertEqual(result, [])

        # Values can be provided as query array: ?foo[]=bar&foo[]=baz

        data = {"price[]": None}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, [])

        data = {"price[]": ["1"]}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, ["1"])

        data = {"price[]": ["1", "2"]}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(sorted(result), ["1", "2"])

        data = {"price[]": ["1", "", "2"]}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(sorted(result), ["1", "2"])

        data = {"price[]": ["1", ""]}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, ["1"])

        data = {"price[]": ["", ""]}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, [])

        data = {"price[]": []}
        result = w.value_from_datadict(data, {}, "price")
        self.assertEqual(result, [])

        result = w.value_from_datadict({}, {}, "price")
        self.assertEqual(result, [])


class QueryArrayMergedWidgetTests(TestCase):
    def setUp(self):
        self.widget = QueryArrayMergedWidget()

    def test_omitted_field_returns_none(self):
        self.assertIsNone(
            self.widget.value_from_datadict(QueryDict(), {}, "topic")
        )

    def test_repeated_key_keeps_first_seen_order_and_dedupes(self):
        data = QueryDict("topic=map&topic=road&topic=map")

        result = self.widget.value_from_datadict(data, {}, "topic")

        self.assertEqual(result, ["map", "road"])

    def test_array_key_keeps_first_seen_order(self):
        data = QueryDict("topic[]=road&topic[]=map")

        result = self.widget.value_from_datadict(data, {}, "topic")

        self.assertEqual(result, ["road", "map"])

    def test_encoded_comma_is_a_single_label(self):
        data = QueryDict("topic=culture%2Carts")

        result = self.widget.value_from_datadict(data, {}, "topic")

        self.assertEqual(result, ["culture,arts"])

    def test_mixed_keys_without_ordered_data_are_marked_ambiguous(self):
        data = QueryDict("topic=map&topic[]=road")

        result = self.widget.value_from_datadict(data, {}, "topic")

        self.assertEqual(list(result), ["map", "road"])
        self.assertEqual(result.ambiguous, ("topic", "topic[]"))

    def test_ordered_data_drives_order_while_bound_data_is_retained(self):
        from django_filters.filterset import OrderedQueryDict

        bound = QueryDict("topic=map&topic[]=road&topic=culture%2Carts")
        data = OrderedQueryDict(
            bound,
            ordered_data=[
                ("topic", "map"),
                ("topic[]", "road"),
                ("topic", "culture,arts"),
            ],
        )

        result = self.widget.value_from_datadict(data, {}, "topic")

        self.assertEqual(list(result), ["map", "road", "culture,arts"])
        # the bound QueryDict groups values per key and loses the interleaving,
        # while the raw sequence preserves the cross-key request order
        self.assertEqual(
            result.bound,
            {"topic": ["map", "culture,arts"], "topic[]": ["road"]},
        )

    def test_render_keeps_comma_boundary_in_separate_inputs(self):
        html = self.widget.render("topic", ["map", "culture,arts"])

        self.assertIn('name="topic" value="map"', html)
        self.assertIn('name="topic" value="culture,arts"', html)
        self.assertNotIn('value="map,culture,arts"', html)

    def test_render_empty_value(self):
        self.assertHTMLEqual(
            self.widget.render("topic", []),
            '<input type="text" name="topic" />',
        )
