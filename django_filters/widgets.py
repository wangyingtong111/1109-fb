from collections.abc import Iterable
from copy import deepcopy
from itertools import chain
from re import search, sub

from django import forms
from django.db.models.fields import BLANK_CHOICE_DASH
from django.forms.utils import flatatt
from django.http import QueryDict
from django.utils.datastructures import MultiValueDict
from django.utils.encoding import force_str
from django.utils.html import conditional_escape
from django.utils.http import urlencode
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _


def _ordered_values(data, name):
    """
    Return the bound values of ``name`` (and its ``name[]`` array alias),
    preserving the order available in the supplied data structure.

    A :class:`~django.http.QueryDict` groups values per key, which is the
    best ordering available once the raw request interleaving is lost.
    """
    alias = "%s[]" % name

    if isinstance(data, QueryDict):
        values = []
        for key, item in data.lists():
            if key in (name, alias):
                values.extend(item)
        return values

    if isinstance(data, MultiValueDict):
        values = list(data.getlist(name))
        if not values:
            values = list(data.getlist(alias))
        return values

    value = data.get(name)
    if value is None:
        value = data.get(alias)
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


class LinkWidget(forms.Widget):
    def __init__(self, attrs=None, choices=()):
        super().__init__(attrs)

        self.choices = choices

    def value_from_datadict(self, data, files, name):
        value = super().value_from_datadict(data, files, name)
        self.data = data
        return value

    def render(self, name, value, attrs=None, choices=(), renderer=None):
        if not hasattr(self, "data"):
            self.data = {}
        if value is None:
            value = ""
        final_attrs = self.build_attrs(self.attrs, extra_attrs=attrs)
        output = ["<ul%s>" % flatatt(final_attrs)]
        options = self.render_options(choices, [value], name)
        if options:
            output.append(options)
        output.append("</ul>")
        return mark_safe("\n".join(output))

    def render_options(self, choices, selected_choices, name):
        selected_choices = set(force_str(v) for v in selected_choices)
        output = []
        for option_value, option_label in chain(self.choices, choices):
            if isinstance(option_label, (list, tuple)):
                for option in option_label:
                    output.append(self.render_option(name, selected_choices, *option))
            else:
                output.append(
                    self.render_option(
                        name, selected_choices, option_value, option_label
                    )
                )
        return "\n".join(output)

    def render_option(self, name, selected_choices, option_value, option_label):
        option_value = force_str(option_value)
        if option_label == BLANK_CHOICE_DASH[0][1]:
            option_label = _("All")
        data = self.data.copy()
        data[name] = option_value
        selected = data == self.data or option_value in selected_choices
        try:
            url = data.urlencode()
        except AttributeError:
            url = urlencode(data)
        return self.option_string() % {
            "attrs": selected and ' class="selected"' or "",
            "query_string": url,
            "label": conditional_escape(option_label),
        }

    def option_string(self):
        return '<li><a%(attrs)s href="?%(query_string)s">%(label)s</a></li>'


class SuffixedMultiWidget(forms.MultiWidget):
    """
    A MultiWidget that allows users to provide custom suffixes instead of indexes.

    - Suffixes must be unique.
    - There must be the same number of suffixes as fields.
    """

    suffixes = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        assert len(self.widgets) == len(self.suffixes)
        assert len(self.suffixes) == len(set(self.suffixes))

    def suffixed(self, name, suffix):
        return "_".join([name, suffix]) if suffix else name

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        for subcontext, suffix in zip(context["widget"]["subwidgets"], self.suffixes):
            subcontext["name"] = self.suffixed(name, suffix)

        return context

    def value_from_datadict(self, data, files, name):
        return [
            widget.value_from_datadict(data, files, self.suffixed(name, suffix))
            for widget, suffix in zip(self.widgets, self.suffixes)
        ]

    def value_omitted_from_data(self, data, files, name):
        return all(
            widget.value_omitted_from_data(data, files, self.suffixed(name, suffix))
            for widget, suffix in zip(self.widgets, self.suffixes)
        )

    def replace_name(self, output, index):
        result = search(r'name="(?P<name>.*)_%d"' % index, output)
        name = result.group("name")
        name = self.suffixed(name, self.suffixes[index])
        name = 'name="%s"' % name

        return sub(r'name=".*_%d"' % index, name, output)

    def decompress(self, value):
        if value is None:
            return [None, None]
        return value


class RangeWidget(SuffixedMultiWidget):
    template_name = "django_filters/widgets/multiwidget.html"
    suffixes = ["min", "max"]

    def __init__(self, attrs=None):
        widgets = (forms.TextInput, forms.TextInput)
        super().__init__(widgets, attrs)

    def decompress(self, value):
        if value:
            return [value.start, value.stop]
        return [None, None]


class DateRangeWidget(RangeWidget):
    suffixes = ["after", "before"]


class LookupChoiceWidget(SuffixedMultiWidget):
    suffixes = [None, "lookup"]

    def decompress(self, value):
        if value is None:
            return [None, None]
        return value


class BooleanWidget(forms.Select):
    """Convert true/false values into the internal Python True/False.
    This can be used for AJAX queries that pass true/false from JavaScript's
    internal types through.
    """

    def __init__(self, attrs=None):
        choices = (("", _("Unknown")), ("true", _("Yes")), ("false", _("No")))
        super().__init__(attrs, choices)

    def render(self, name, value, attrs=None, renderer=None):
        try:
            value = {True: "true", False: "false", "1": "true", "0": "false"}[value]
        except KeyError:
            value = ""
        return super().render(name, value, attrs, renderer=renderer)

    def value_from_datadict(self, data, files, name):
        value = data.get(name, None)
        if isinstance(value, str):
            value = value.lower()

        return {
            "1": True,
            "0": False,
            "true": True,
            "false": False,
            True: True,
            False: False,
        }.get(value, None)


class BaseCSVWidget(forms.Widget):
    # Surrogate widget for rendering multiple values
    surrogate = forms.TextInput

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if isinstance(self.surrogate, type):
            self.surrogate = self.surrogate()
        else:
            self.surrogate = deepcopy(self.surrogate)

    def _isiterable(self, value):
        return isinstance(value, Iterable) and not isinstance(value, str)

    def value_from_datadict(self, data, files, name):
        value = super().value_from_datadict(data, files, name)

        if value is not None:
            if value == "":  # empty value should parse as an empty list
                return []
            if isinstance(value, list):
                # since django.forms.widgets.SelectMultiple tries to use getlist
                # if available, we should return value if it's already an array
                return value
            return value.split(",")
        return None

    def render(self, name, value, attrs=None, renderer=None):
        if not self._isiterable(value):
            value = [value]

        if len(value) <= 1:
            # delegate to main widget (Select, etc...) if not multiple values
            value = value[0] if value else ""
            return super().render(name, value, attrs, renderer=renderer)

        # if we have multiple values, we need to force render as a text input
        # (otherwise, the additional values are lost)
        value = [force_str(self.surrogate.format_value(v)) for v in value]
        value = ",".join(list(value))

        return self.surrogate.render(name, value, attrs, renderer=renderer)


class CSVWidget(BaseCSVWidget, forms.TextInput):
    def __init__(self, *args, attrs=None, **kwargs):
        super().__init__(*args, attrs, **kwargs)

        if attrs is not None:
            self.surrogate.attrs.update(attrs)


class QueryArrayWidget(BaseCSVWidget, forms.TextInput):
    """
    Enables request query array notation that might be consumed by MultipleChoiceFilter

    1. Values can be provided as csv string:  ?foo=bar,baz
    2. Values can be provided as query array: ?foo[]=bar&foo[]=baz
    3. Values can be provided as query array: ?foo=bar&foo=baz

    Note: Duplicate and empty values are skipped from results
    """

    def value_from_datadict(self, data, files, name):
        if not isinstance(data, MultiValueDict):
            data = data.copy()
            for key, value in data.items():
                # treat value as csv string: ?foo=1,2
                if isinstance(value, str):
                    data[key] = [x.strip() for x in value.rstrip(",").split(",") if x]
            data = MultiValueDict(data)

        values_list = data.getlist(name, data.getlist("%s[]" % name)) or []

        # apparently its an array, so no need to process it's values as csv
        # ?foo=1&foo=2 -> data.getlist(foo) -> foo = [1, 2]
        # ?foo[]=1&foo[]=2 -> data.getlist(foo[]) -> foo = [1, 2]
        if len(values_list) > 0:
            ret = [x for x in values_list if x]
        else:
            ret = []

        return list(set(ret))


class QueryArrayMergedWidget(BaseCSVWidget, forms.TextInput):
    """
    Explicitly merge the legacy repeated-key (``?topic=map&topic=road``) and
    the array (``?topic[]=map&topic[]=road``) notations of the same filter.

    Unlike :class:`QueryArrayWidget`, values are never split on commas. A
    value such as ``culture%2Carts`` is therefore treated as the single label
    ``culture,arts``. Duplicate selections are removed while keeping the
    position of the first occurrence of each value.

    A :class:`~django.http.QueryDict` preserves the request order of the
    values sharing a key. When both ``name`` and ``name[]`` are used, their
    relative order can only be recovered from the original request. Pass that
    sequence as the FilterSet's ``query_string`` argument. Without it, the
    interleaving cannot be determined and the field raises a validation
    error rather than guessing an order.

    If the bound data was preprocessed by the caller, the raw sequence is
    cross-checked against it. Values removed from the bound data are never
    reintroduced into the query.
    """

    def value_from_datadict(self, data, files, name):
        alias = "%s[]" % name
        has_key = name in data
        has_alias = alias in data

        if not has_key and not has_alias:
            return None

        bound_values = self._deduplicate(_ordered_values(data, name))
        if not bound_values:
            return []

        ordered_data = getattr(data, "ordered_data", None)
        if ordered_data is not None:
            raw_pairs = [
                (key, value)
                for key, value in ordered_data
                if key in (name, alias)
            ]
            raw_values = self._deduplicate(value for _, value in raw_pairs)
            grouped_bound = self._grouped_bound_values(data, name, alias)
            return _MergedWidgetValue(
                raw_values,
                field_name=name,
                bound=grouped_bound,
            )

        if has_key and has_alias:
            return _MergedWidgetValue(
                bound_values, field_name=name, ambiguous=(name, alias)
            )

        return bound_values

    def value_omitted_from_data(self, data, files, name):
        return name not in data and "%s[]" % name not in data

    def _grouped_bound_values(self, data, name, alias):
        if isinstance(data, QueryDict):
            return {
                key: self._deduplicate(values)
                for key, values in data.lists()
                if key in (name, alias)
            }
        if isinstance(data, MultiValueDict):
            return {
                key: self._deduplicate(data.getlist(key))
                for key in (name, alias)
                if key in data
            }
        return {
            key: self._deduplicate(
                data[key]
                if isinstance(data[key], (list, tuple))
                else [data[key]]
            )
            for key in (name, alias)
            if key in data
        }

    @staticmethod
    def _deduplicate(values):
        seen = set()
        result = []
        for value in values:
            if value and value not in seen:
                seen.add(value)
                result.append(value)
        return result

    def render(self, name, value, attrs=None, renderer=None):
        """
        Render each selection as its own ``name`` input so that a label
        containing a comma keeps its boundary when the form is echoed or
        used to build the next request.
        """
        if not self._isiterable(value):
            value = [value]

        values = [force_str(self.surrogate.format_value(v)) for v in value if v]
        if not values:
            return self.surrogate.render(name, "", attrs, renderer=renderer)

        return mark_safe(
            "".join(
                self.surrogate.render(name, item, attrs, renderer=renderer)
                for item in values
            )
        )


class _MergedWidgetValue(list):
    """
    A widget result carrying everything the field needs to validate the
    merge. The list contents are the selections in request order; ``bound``
    maps each submitted key to its bound, deduplicated values.
    """

    def __init__(self, values, field_name, ambiguous=None, bound=None):
        super().__init__(values)
        self.field_name = field_name
        self.ambiguous = ambiguous
        self.bound = bound
