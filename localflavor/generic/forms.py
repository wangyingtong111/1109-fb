from django import forms
from django.core.exceptions import ValidationError
from django.forms.utils import from_current_timezone

from . import dates as _dates
from .validators import IBAN_COUNTRY_CODE_LENGTH, BICValidator, IBANValidator

AmbiguousDateError = _dates.AmbiguousDateError
AmbiguousDateTimeError = _dates.AmbiguousDateTimeError
DateCandidate = _dates.DateCandidate
DateResolution = _dates.DateResolution
resolve_date = _dates.resolve_date
resolve_datetime = _dates.resolve_datetime

DEFAULT_DATE_INPUT_FORMATS = (
    '%Y-%m-%d', '%d/%m/%Y', '%d/%m/%y',  # '2006-10-25', '25/10/2006', '25/10/06'
    '%b %d %Y', '%b %d, %Y',             # 'Oct 25 2006', 'Oct 25, 2006'
    '%d %b %Y', '%d %b, %Y',             # '25 Oct 2006', '25 Oct, 2006'
    '%B %d %Y', '%B %d, %Y',             # 'October 25 2006', 'October 25, 2006'
    '%d %B %Y', '%d %B, %Y',             # '25 October 2006', '25 October, 2006'
)

DEFAULT_DATETIME_INPUT_FORMATS = (
    '%Y-%m-%d %H:%M:%S',     # '2006-10-25 14:30:59'
    '%Y-%m-%d %H:%M',        # '2006-10-25 14:30'
    '%Y-%m-%d',              # '2006-10-25'
    '%d/%m/%Y %H:%M:%S',     # '25/10/2006 14:30:59'
    '%d/%m/%Y %H:%M',        # '25/10/2006 14:30'
    '%d/%m/%Y',              # '25/10/2006'
    '%d/%m/%y %H:%M:%S',     # '25/10/06 14:30:59'
    '%d/%m/%y %H:%M',        # '25/10/06 14:30'
    '%d/%m/%y',              # '25/10/06'
)


def _selection_from_data(data, name):
    input_format = data.get(name + "_format") or data.get(name + "_input_format")
    preferred_format = (
        data.get(name + "_preferred_format")
        or data.get(name + "_order")
        or data.get(name + "_date_order")
    )
    source = data.get(name + "_source")
    if not any((input_format, preferred_format, source)):
        return None
    return {
        "input_format": input_format,
        "preferred_format": preferred_format,
        "source": source,
    }


class AmbiguousDateInput(forms.DateInput):
    """A date input which can carry an explicit format or source in form data."""

    def value_from_datadict(self, data, files, name):
        value = super().value_from_datadict(data, files, name)
        selection = _selection_from_data(data, name)
        if selection is None:
            return value
        return {"value": value, **selection}


class AmbiguousDateTimeInput(forms.DateTimeInput):
    """A datetime input which can carry an explicit format or source."""

    def value_from_datadict(self, data, files, name):
        value = super().value_from_datadict(data, files, name)
        selection = _selection_from_data(data, name)
        if selection is None:
            return value
        return {"value": value, **selection}


class AmbiguousSplitDateTimeWidget(forms.SplitDateTimeWidget):
    """Split widget that preserves a date format choice from form data."""

    def __init__(self, attrs=None, date_format=None, time_format=None,
                 date_attrs=None, time_attrs=None):
        super().__init__(
            attrs=attrs,
            date_format=date_format,
            time_format=time_format,
            date_attrs=date_attrs,
            time_attrs=time_attrs,
        )
        self.widgets[0] = AmbiguousDateInput(
            attrs=attrs if date_attrs is None else date_attrs,
            format=date_format,
        )


def _pop_alias(kwargs, aliases, default):
    values = [kwargs.pop(alias) for alias in aliases if alias in kwargs]
    if not values:
        return default
    return default if default is not None else values[0]


class _AmbiguousTemporalFieldMixin:

    temporal_parser = None
    as_date = False

    def __init__(
        self,
        *,
        preferred_input_format=None,
        preferred_format=None,
        format_preference=None,
        preferred_order=None,
        date_order=None,
        prefer_day_first=False,
        prefer_day=False,
        day_first=False,
        source=None,
        preferred_source=None,
        format_sources=None,
        source_formats=None,
        candidate_validator=None,
        group_validator=None,
        allow_ambiguous=False,
        **kwargs,
    ):
        allow_alias = _pop_alias(kwargs, ("allow_ambiguity",), None)
        if allow_alias is not None:
            allow_ambiguous = allow_alias
        preferred_input_format = _pop_alias(
            kwargs,
            ("default_input_format",),
            preferred_input_format,
        )
        preferred_format = _pop_alias(
            kwargs,
            (
                "date_format", "prefer", "preference", "preferred",
                "order", "format", "selected_format",
            ),
            preferred_format,
        )
        source = _pop_alias(kwargs, ("format_source",), source)
        format_sources = _pop_alias(kwargs, ("sources",), format_sources)
        group_validator = _pop_alias(
            kwargs,
            ("candidates_validator", "range_validator"),
            group_validator,
        )
        self.preferred_input_format = preferred_input_format
        self.preferred_format = (
            preferred_format
            or format_preference
            or preferred_order
            or date_order
        )
        self.format_preference = self.preferred_format
        self.prefer_day_first = prefer_day_first or prefer_day or day_first
        self.source = source if source is not None else preferred_source
        self.format_sources = format_sources or source_formats or {}
        self.candidate_validator = candidate_validator
        self.group_validator = group_validator
        self.allow_ambiguous = allow_ambiguous
        self.last_resolution = None
        self.last_input_format = None
        self.last_candidates = ()
        super().__init__(**kwargs)

    @property
    def last_receipt(self):
        return self.last_resolution

    @property
    def receipt(self):
        return self.last_resolution

    @property
    def last_parse_result(self):
        return self.last_resolution

    @property
    def used_format(self):
        return self.last_input_format

    @property
    def used_input_format(self):
        return self.last_input_format

    @property
    def audit(self):
        if self.last_resolution is None:
            return None
        return self.last_resolution.as_dict()

    @property
    def candidates(self):
        return self.last_candidates

    @property
    def candidate_dates(self):
        return tuple(candidate.date for candidate in self.last_candidates)

    def get_candidates(self, value):
        try:
            resolution = self._resolve(value)
        except AmbiguousDateError as error:
            return error.candidates
        return resolution.candidates

    def _resolve(self, value, **overrides):
        options = {
            "preferred_input_format": self.preferred_input_format,
            "preferred_format": self.preferred_format,
            "format_preference": self.format_preference,
            "prefer_day_first": self.prefer_day_first,
            "format_sources": self.format_sources,
            "source": self.source,
            "candidate_validator": self.candidate_validator,
            "group_validator": self.group_validator,
            "allow_ambiguous": self.allow_ambiguous,
        }
        aliases = {
            "prefer": "preferred_format",
            "preference": "preferred_format",
            "preferred": "preferred_format",
            "order": "preferred_format",
            "date_format": "preferred_format",
            "format": "input_format",
            "chosen_format": "input_format",
            "selected_format": "input_format",
            "default_input_format": "preferred_input_format",
            "format_source": "source",
            "source_formats": "format_sources",
            "sources": "format_sources",
            "allow_ambiguity": "allow_ambiguous",
            "candidates_validator": "group_validator",
            "range_validator": "group_validator",
            "day_first": "prefer_day_first",
            "prefer_day": "prefer_day_first",
            "receipt": "candidate",
            "previous": "candidate",
            "choice": "candidate",
            "selected": "candidate",
            "chosen": "candidate",
            "choice_index": "candidate_index",
            "preferred_source": "source",
        }
        for alias, option in aliases.items():
            if alias in overrides:
                overrides[option] = overrides.pop(alias)
        options.update(overrides)
        resolver = resolve_date if self.as_date else resolve_datetime
        try:
            resolution = resolver(value, self.input_formats, **options)
        except AmbiguousDateError as error:
            self.last_resolution = None
            self.last_input_format = None
            self.last_candidates = error.candidates
            raise
        self.last_resolution = resolution
        self.last_input_format = resolution.input_format
        self.last_candidates = resolution.candidates
        return resolution

    def resolve(self, value, **overrides):
        return self._resolve(value, **overrides)

    parse = resolve

    def to_python(self, value):
        resolution = self._resolve(value)
        if resolution.rule == "invalid":
            raise ValidationError(
                self.error_messages["invalid"],
                code="invalid",
                params={"value": value},
            )
        return self._convert_value(resolution.value)

    def clean(self, value, **overrides):
        resolution = self._resolve(value, **overrides)
        if resolution.rule == "invalid":
            raise ValidationError(
                self.error_messages["invalid"],
                code="invalid",
                params={"value": value},
            )
        value = self._convert_value(resolution.value)
        self.validate(value)
        self.run_validators(value)
        return value

    def _convert_value(self, value):
        if value is None or self.as_date:
            return value
        return from_current_timezone(value)

    def prepare_value(self, value):
        if isinstance(value, DateResolution):
            value = value.value
        return super().prepare_value(value)


class DateField(_AmbiguousTemporalFieldMixin, forms.DateField):
    """A date input field which uses non-US date input formats by default.

    If several allowed formats produce different dates, the input is reported
    as ambiguous instead of silently taking the first match. Pass
    ``preferred_format`` (for example ``"day-first"``), an explicit
    ``input_format`` to ``clean()``, or a source-to-format mapping to resolve
    it. The chosen format and candidates are available on ``last_resolution``.
    """

    as_date = True
    widget = AmbiguousDateInput

    def __init__(self, input_formats=None, **kwargs):
        input_formats = input_formats or DEFAULT_DATE_INPUT_FORMATS
        super().__init__(input_formats=input_formats, **kwargs)


class DateTimeField(_AmbiguousTemporalFieldMixin, forms.DateTimeField):
    """A date and time input field which uses non-US date and time input formats by default.

    Ambiguous date interpretations are handled in the same way as
    :class:`DateField`.
    """

    as_date = False
    widget = AmbiguousDateTimeInput

    def __init__(self, input_formats=None, **kwargs):
        input_formats = input_formats or DEFAULT_DATETIME_INPUT_FORMATS
        super().__init__(input_formats=input_formats, **kwargs)


class SplitDateTimeField(forms.SplitDateTimeField):
    """Split date and time input fields which use non-US date and time input formats by default.

    Only the date part is reported when its input is ambiguous. A
    :class:`~localflavor.generic.dates.DateResolution` can be supplied as the
    date part to retain a previously confirmed choice when only the time is
    updated.
    """

    widget = AmbiguousSplitDateTimeWidget

    def __init__(
        self,
        input_date_formats=None,
        input_time_formats=None,
        *,
        preferred_input_format=None,
        preferred_format=None,
        format_preference=None,
        preferred_order=None,
        date_order=None,
        prefer_day_first=False,
        prefer_day=False,
        day_first=False,
        source=None,
        preferred_source=None,
        format_sources=None,
        source_formats=None,
        candidate_validator=None,
        group_validator=None,
        allow_ambiguous=False,
        **kwargs,
    ):
        input_formats_alias = kwargs.pop("input_formats", None)
        if input_date_formats is None:
            input_date_formats = input_formats_alias
        allow_alias = _pop_alias(kwargs, ("allow_ambiguity",), None)
        if allow_alias is not None:
            allow_ambiguous = allow_alias
        preferred_input_format = _pop_alias(
            kwargs,
            ("default_input_format",),
            preferred_input_format,
        )
        preferred_format = _pop_alias(
            kwargs,
            (
                "date_format", "prefer", "preference", "preferred",
                "order", "format", "selected_format",
            ),
            preferred_format,
        )
        source = _pop_alias(kwargs, ("format_source",), source)
        format_sources = _pop_alias(kwargs, ("sources",), format_sources)
        group_validator = _pop_alias(
            kwargs,
            ("candidates_validator", "range_validator"),
            group_validator,
        )
        input_date_formats = input_date_formats or DEFAULT_DATE_INPUT_FORMATS
        errors = self.default_error_messages.copy()
        if "error_messages" in kwargs:
            errors.update(kwargs["error_messages"])
        localize = kwargs.get("localize", False)
        date_field = DateField(
            input_formats=input_date_formats,
            error_messages={"invalid": errors["invalid_date"]},
            localize=localize,
            preferred_input_format=preferred_input_format,
            preferred_format=preferred_format,
            format_preference=format_preference,
            preferred_order=preferred_order,
            date_order=date_order,
            prefer_day_first=prefer_day_first,
            prefer_day=prefer_day,
            day_first=day_first,
            source=source,
            preferred_source=preferred_source,
            format_sources=format_sources,
            source_formats=source_formats,
            candidate_validator=candidate_validator,
            group_validator=group_validator,
            allow_ambiguous=allow_ambiguous,
        )
        time_field = forms.TimeField(
            input_formats=input_time_formats,
            error_messages={"invalid": errors["invalid_time"]},
            localize=localize,
        )
        forms.MultiValueField.__init__(self, (date_field, time_field), **kwargs)
        self.last_resolution = None

    @property
    def date_field(self):
        return self.fields[0]

    @property
    def last_input_format(self):
        return self.date_field.last_input_format

    @property
    def last_candidates(self):
        return self.date_field.last_candidates

    @property
    def candidate_dates(self):
        return tuple(candidate.date for candidate in self.last_candidates)

    @property
    def last_receipt(self):
        return self.last_resolution

    @property
    def receipt(self):
        return self.last_resolution

    @property
    def used_format(self):
        return self.last_input_format

    @property
    def audit(self):
        if self.last_resolution is None:
            return None
        return self.last_resolution.as_dict()

    def clean(self, value, **overrides):
        if isinstance(value, dict):
            date_value = value.get("date", value.get("value"))
            if any(
                key in value
                for key in (
                    "input_format",
                    "format",
                    "preferred_format",
                    "order",
                    "source",
                )
            ):
                date_value = {
                    "value": date_value,
                    "input_format": value.get("input_format") or value.get("format"),
                    "preferred_format": (
                        value.get("preferred_format") or value.get("order")
                    ),
                    "source": value.get("source"),
                }
            value = [
                date_value,
                value.get("time"),
            ]
        elif isinstance(value, (tuple, list)):
            value = list(value)
            if len(value) > 1 and value[0] in self.empty_values and self.initial:
                value[0] = self.initial
        previous_options = {}
        date_field = self.date_field
        option_names = (
            "preferred_input_format",
            "preferred_format",
            "format_preference",
            "prefer_day_first",
            "source",
            "format_sources",
            "candidate_validator",
            "group_validator",
            "allow_ambiguous",
        )
        try:
            for option, option_value in overrides.items():
                if option in option_names:
                    previous_options[option] = getattr(date_field, option)
                    setattr(date_field, option, option_value)
            cleaned = super().clean(value)
        finally:
            for option, option_value in previous_options.items():
                setattr(date_field, option, option_value)
            self.last_resolution = self.date_field.last_resolution
        return cleaned


class IBANFormField(forms.CharField):
    """
    An IBAN consists of up to 34 alphanumeric characters.

    To limit validation to specific countries, set the 'include_countries' argument with a tuple or list of ISO 3166-1
    alpha-2 codes. For example, `include_countries=('NL', 'BE, 'LU')`.

    A list of countries that use IBANs as part of SEPA is included for convenience. To use this feature, set
    `include_countries=IBAN_SEPA_COUNTRIES` as an argument to the field.

    Example:

    .. code-block:: python

        from django import forms
        from localflavor.generic.forms import IBANFormField
        from localflavor.generic.countries.sepa import IBAN_SEPA_COUNTRIES

        class MyForm(forms.Form):
            iban = IBANFormField(include_countries=IBAN_SEPA_COUNTRIES)

    In addition to validating official IBANs, this field can optionally validate unofficial IBANs that have been
    catalogued by Nordea by setting the `use_nordea_extensions` argument to True.

    https://en.wikipedia.org/wiki/International_Bank_Account_Number

    .. versionadded:: 1.1
    """

    def __init__(self, use_nordea_extensions=False, include_countries=None, **kwargs):
        # The IBANValidator handles the length check, so we don't need to use the form min and max length validators.
        kwargs.pop("max_length", None)
        self.default_validators = [IBANValidator(use_nordea_extensions, include_countries)]
        super().__init__(**kwargs)

        # We still need to use max_length=42 in the <input ...> instead of max_length=34 (from the model) to
        # account for the spaces in the formatted value.
        self.widget.attrs["max_length"] = 42

    def to_python(self, value):
        value = super().to_python(value)
        if value in self.empty_values:
            return value
        return value.upper().replace(' ', '').replace('-', '')

    def prepare_value(self, value):
        """The display format for IBAN has a space every 4 characters."""
        if value is None:
            return value
        grouping = 4
        value = value.upper().replace(' ', '').replace('-', '')
        return ' '.join(value[i:i + grouping] for i in range(0, len(value), grouping))


class BICFormField(forms.CharField):
    """
    A BIC consists of 8 (BIC8) or 11 (BIC11) alphanumeric characters.

    BICs are also known as SWIFT-BIC, BIC code, SWIFT ID, SWIFT code or ISO 9362.

    https://en.wikipedia.org/wiki/ISO_9362

    .. versionadded:: 1.1
    """

    default_validators = [BICValidator()]

    def __init__(self, **kwargs):
        kwargs.setdefault('max_length', 11)
        super().__init__(**kwargs)

    def to_python(self, value):
        # BIC is always written in upper case.
        # https://www2.swift.com/uhbonline/books/public/en_uk/bic_policy/bic_policy.pdf
        value = super().to_python(value)
        if value in self.empty_values:
            return value
        return value.upper().replace(" ", "")

    def prepare_value(self, value):
        # BIC is always written in upper case.
        value = super().prepare_value(value)
        if value is not None:
            return value.upper()
        return value
