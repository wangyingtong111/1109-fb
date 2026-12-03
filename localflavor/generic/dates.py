import datetime
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


DAY_FIRST = "day-first"
MONTH_FIRST = "month-first"
ISO = "iso"


def _format_order(input_format):
    """Return a stable label describing the order of the date components."""
    normalized = input_format.lower()
    year_at_start = normalized.startswith("%y")
    if year_at_start:
        return ISO

    day = normalized.find("%d")
    month = normalized.find("%m")
    if day == -1 or month == -1:
        return None
    return DAY_FIRST if day < month else MONTH_FIRST


def _normalize_preference(value):
    if value is None:
        return None
    normalized = str(value).strip().lower()
    aliases = {
        "day": DAY_FIRST,
        "day-first": DAY_FIRST,
        "day_first": DAY_FIRST,
        "dmy": DAY_FIRST,
        "d/m/y": DAY_FIRST,
        "month": MONTH_FIRST,
        "month-first": MONTH_FIRST,
        "month_first": MONTH_FIRST,
        "mdy": MONTH_FIRST,
        "m/d/y": MONTH_FIRST,
        "iso": ISO,
        "iso8601": ISO,
        "ymd": ISO,
        "year-first": ISO,
        "year_first": ISO,
    }
    return aliases.get(normalized, value)


@dataclass(frozen=True, eq=False)
class DateCandidate:
    """One possible interpretation of an input value."""

    value: object
    input_format: str
    source: object = None

    @property
    def date(self):
        if isinstance(self.value, datetime.datetime):
            return self.value.date()
        return self.value

    @property
    def candidate_date(self):
        return self.date

    @property
    def format_order(self):
        return self.order

    @property
    def format(self):
        return self.input_format

    @property
    def format_source(self):
        return self.source

    @property
    def order(self):
        return _format_order(self.input_format)

    @property
    def label(self):
        return self.order or self.input_format

    @property
    def formatted(self):
        return _format_candidate_value(self.value)

    def __str__(self):
        return "{} ({}, {})".format(self.formatted, self.label, self.input_format)

    def __eq__(self, other):
        if isinstance(other, DateCandidate):
            return (
                self.value,
                self.input_format,
                self.source,
            ) == (
                other.value,
                other.input_format,
                other.source,
            )
        return self.value == other

    def __hash__(self):
        return hash(self.value)


@dataclass(frozen=True, eq=False)
class DateResolution:
    """A date together with the rule and input format used to obtain it."""

    value: object
    input_format: str = None
    candidates: tuple = ()
    source: object = None
    explicit: bool = False
    ambiguous: bool = False
    historical: bool = False
    rule: str = "single-value"
    raw_input: object = None
    input_formats: tuple = ()
    format_sources: dict = field(default_factory=dict)

    @property
    def date(self):
        if isinstance(self.value, datetime.datetime):
            return self.value.date()
        return self.value

    @property
    def datetime(self):
        if isinstance(self.value, datetime.datetime):
            return self.value
        if isinstance(self.value, datetime.date):
            return datetime.datetime.combine(self.value, datetime.time())
        return self.value

    @property
    def chosen_format(self):
        return self.input_format

    @property
    def format(self):
        return self.input_format

    @property
    def format_source(self):
        return self.source

    @property
    def used_format(self):
        return self.input_format

    @property
    def allowed_formats(self):
        return self.input_formats

    @property
    def candidate_dates(self):
        return self.dates

    @property
    def candidate_values(self):
        return tuple(candidate.value for candidate in self.candidates)

    @property
    def reason(self):
        return self.rule

    @property
    def explicit_choice(self):
        return self.explicit

    @property
    def confirmed(self):
        return self.explicit or self.historical

    @property
    def dates(self):
        return tuple(candidate.date for candidate in self.candidates)

    def as_dict(self):
        return {
            "value": (
                None if self.value is None else _format_candidate_value(self.value)
            ),
            "input_format": self.input_format,
            "source": self.source,
            "explicit": self.explicit,
            "ambiguous": self.ambiguous,
            "historical": self.historical,
            "rule": self.rule,
            "input_formats": self.input_formats,
            "candidates": [
                {
                    "value": candidate.formatted,
                    "input_format": candidate.input_format,
                    "source": candidate.source,
                }
                for candidate in self.candidates
            ],
        }

    to_dict = as_dict

    @classmethod
    def from_dict(cls, data):
        value = data.get("value")
        if isinstance(value, str):
            value = _candidate_value_from_data(value)
        candidates = tuple(
            DateCandidate(
                value=_candidate_value_from_data(candidate.get("value")),
                input_format=candidate.get("input_format"),
                source=candidate.get("source"),
            )
            for candidate in data.get("candidates", ())
        )
        return cls(
            value=value,
            input_format=data.get("input_format"),
            candidates=candidates,
            source=data.get("source"),
            explicit=data.get("explicit", False),
            ambiguous=data.get("ambiguous", False),
            historical=data.get("historical", True),
            rule=data.get("rule", "saved-resolution"),
            raw_input=data.get("raw_input"),
            input_formats=tuple(data.get("input_formats", ())),
            format_sources=data.get("format_sources", {}),
        )

    def __str__(self):
        return _format_candidate_value(self.value)

    def __eq__(self, other):
        if isinstance(other, DateResolution):
            return self.as_dict() == other.as_dict()
        return self.value == other

    def __hash__(self):
        return hash(self.value)


ResolvedDate = DateResolution
DateSelection = DateResolution
DateParseResult = DateResolution


class AmbiguousDateError(ValidationError):
    """A date input can be parsed in more than one way."""

    def __init__(
        self,
        value,
        candidates,
        *,
        input_formats=(),
        source=None,
        message=None,
    ):
        self.value = value
        self.candidates = tuple(candidates)
        self.input_formats = tuple(input_formats)
        self.allowed_formats = self.input_formats
        self.source = source
        self.dates = tuple(candidate.date for candidate in self.candidates)
        self.candidate_dates = self.dates
        self.candidate_values = tuple(candidate.value for candidate in self.candidates)
        self.code = "ambiguous_date"
        if message is None:
            message = _ambiguous_message(value, self.candidates)
        super().__init__(message, code=self.code)

    @property
    def chosen_candidates(self):
        return self.candidates

    @property
    def choices(self):
        return self.candidates



AmbiguousDateTimeError = AmbiguousDateError
AmbiguousDateValidationError = AmbiguousDateError
DateAmbiguityError = AmbiguousDateError


def _ambiguous_message(value, candidates):
    options = ", ".join(str(candidate) for candidate in candidates)
    return _("%(value)s is ambiguous. Choose one of: %(options)s.") % {
        "value": value,
        "options": options,
    }


def _format_candidate_value(value):
    if isinstance(value, datetime.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, datetime.date):
        return value.isoformat()
    return str(value)


def _candidate_value_from_data(value):
    if not isinstance(value, str):
        return value
    if not value:
        return None
    if "T" in value or " " in value:
        return datetime.datetime.fromisoformat(value)
    return datetime.date.fromisoformat(value)


def _coerce_formats(input_formats):
    if not input_formats:
        return ()
    return tuple(str(input_format) for input_format in input_formats)


def _formats_for_source(source, format_sources):
    if source is None or not format_sources or source not in format_sources:
        return ()
    formats = format_sources[source]
    if isinstance(formats, str):
        formats = (formats,)
    return _coerce_formats(formats)


def _matches_preference(candidate, preference):
    preference = _normalize_preference(preference)
    if preference is None:
        return False
    if isinstance(preference, str) and "%" in preference:
        return candidate.input_format == preference
    return candidate.order == preference


def _candidate_passes_validator(candidate, validator):
    if validator is None:
        return True
    try:
        result = validator(candidate)
    except TypeError:
        result = validator(candidate.value)
    return result is not False


def _apply_group_validator(candidates, validator):
    if validator is None:
        return candidates
    result = validator(candidates)
    if result is None:
        return candidates
    if result is False:
        return ()
    return tuple(result)


def _parse_candidates(value, input_formats, *, parser, source=None):
    candidates = []
    for input_format in _coerce_formats(input_formats):
        try:
            parsed = parser(value, input_format)
        except (TypeError, ValueError):
            continue
        candidates.append(
            DateCandidate(value=parsed, input_format=input_format, source=source)
        )
    return candidates


def _unique_candidates(candidates):
    unique = []
    for candidate in candidates:
        if any(existing.value == candidate.value for existing in unique):
            continue
        unique.append(candidate)
    return tuple(unique)


def _select_by_preference(candidates, preference, prefer_day_first):
    if prefer_day_first and preference is None:
        preference = DAY_FIRST

    if preference is None:
        return [], None
    selected = [
        candidate for candidate in candidates
        if _matches_preference(candidate, preference)
    ]
    if selected:
        return selected, "date-order-preference"
    return [], None


def _select_by_source(candidates, source, format_sources):
    source_formats = _formats_for_source(source, format_sources)
    if isinstance(source, str) and "%" in source:
        source_formats = (source,)
    if not source_formats:
        return [], None
    selected = [
        candidate for candidate in candidates
        if candidate.input_format in source_formats
    ]
    if selected:
        return selected, "format-source"

    normalized_source = _normalize_preference(source)
    if normalized_source in (DAY_FIRST, MONTH_FIRST, ISO):
        selected = [
            candidate for candidate in candidates
            if candidate.order == normalized_source
        ]
        if selected:
            return selected, "format-source"
    return [], None


def _select_candidate(candidates, *, input_format=None, source=None, preference=None,
                      format_sources=None, prefer_day_first=False):
    if input_format is not None:
        return [
            candidate for candidate in candidates
            if candidate.input_format == input_format
        ], "explicit-format"
    selected, rule = _select_by_preference(
        candidates,
        preference,
        prefer_day_first,
    )
    if selected:
        return selected, rule
    return _select_by_source(candidates, source, format_sources)


def _unwrap_selection(value):
    """Return raw input, format choice, source, previous resolution, preference."""
    if isinstance(value, DateResolution):
        return value.raw_input, value.input_format, value.source, value, None

    if isinstance(value, dict):
        if any(key in value for key in ("rule", "candidates", "historical")):
            resolution = DateResolution.from_dict(value)
            return (
                resolution.raw_input,
                resolution.input_format,
                resolution.source,
                resolution,
                None,
            )
        raw = value.get("value", value.get("date"))
        selected_format = (
            value.get("input_format")
            or value.get("format")
            or value.get("chosen_format")
        )
        return (
            raw,
            selected_format,
            value.get("source"),
            value.get("resolution"),
            value.get("preferred_format") or value.get("order"),
        )

    if isinstance(value, (tuple, list)) and len(value) in (2, 3):
        raw, selected_format = value[0], value[1]
        source = value[2] if len(value) == 3 else None
        return raw, selected_format, source, None, None

    return value, None, None, None, None


def _reuse_resolution(resolution, *, as_date):
    value = resolution.value
    if as_date and isinstance(value, datetime.datetime):
        value = value.date()
    elif (
        not as_date
        and isinstance(value, datetime.date)
        and not isinstance(value, datetime.datetime)
    ):
        value = datetime.datetime.combine(value, datetime.time())
    return DateResolution(
        value=value,
        input_format=resolution.input_format,
        candidates=resolution.candidates,
        source=resolution.source,
        explicit=resolution.explicit,
        ambiguous=resolution.ambiguous,
        historical=True,
        rule=resolution.rule,
        raw_input=resolution.raw_input,
        input_formats=resolution.input_formats,
        format_sources=resolution.format_sources,
    )


def _coerce_temporal_value(value, *, as_date):
    if as_date and isinstance(value, datetime.datetime):
        return value.date()
    if (
        not as_date
        and isinstance(value, datetime.date)
        and not isinstance(value, datetime.datetime)
    ):
        return datetime.datetime.combine(value, datetime.time())
    return value


def _direct_resolution(value, *, selected_format, source, previous, formats,
                       format_sources):
    return DateResolution(
        value=value,
        input_format=selected_format,
        source=source,
        explicit=selected_format is not None or source is not None,
        historical=previous is not None,
        rule="saved-resolution" if previous is not None else "python-value",
        raw_input=value,
        input_formats=formats,
        format_sources=format_sources,
    )


def _empty_resolution(raw, *, selected_format, source, formats, format_sources):
    return DateResolution(
        value=None,
        input_format=selected_format,
        source=source,
        explicit=selected_format is not None,
        rule="empty",
        raw_input=raw,
        input_formats=formats,
        format_sources=format_sources,
    )


def _invalid_resolution(raw, *, source, formats, format_sources):
    return DateResolution(
        value=None,
        source=source,
        explicit=False,
        rule="invalid",
        raw_input=raw,
        input_formats=formats,
        format_sources=format_sources,
    )


def _filter_candidates(candidates, candidate_validator, group_validator):
    if candidate_validator is not None:
        candidates = tuple(
            candidate for candidate in candidates
            if _candidate_passes_validator(candidate, candidate_validator)
        )
    candidates = _apply_group_validator(candidates, group_validator)
    return _unique_candidates(candidates)


def _chosen_candidate(candidates, candidate_index, candidate, selected_date):
    chosen = None
    if candidate_index is not None:
        try:
            chosen = candidates[int(candidate_index)]
        except (IndexError, TypeError, ValueError):
            chosen = None
    if candidate is not None:
        if isinstance(candidate, DateCandidate):
            chosen = candidate
        elif isinstance(candidate, int):
            try:
                chosen = candidates[candidate]
            except IndexError:
                chosen = None
        else:
            chosen = next(
                (item for item in candidates if item.value == candidate),
                None,
            )
    if selected_date is not None:
        chosen = next(
            (item for item in candidates if item.date == selected_date),
            None,
        )
    return chosen


def _finalize_resolution(
    candidates,
    *,
    selected_format,
    source,
    previous,
    raw,
    formats,
    format_sources,
    preference,
    prefer_day_first,
    allow_ambiguous,
    candidate_index,
    candidate,
    selected_date,
):
    chosen = _chosen_candidate(
        candidates,
        candidate_index,
        candidate,
        selected_date,
    )
    if chosen is not None:
        return DateResolution(
            value=chosen.value,
            input_format=chosen.input_format,
            candidates=candidates,
            source=source,
            explicit=True,
            historical=previous is not None,
            rule="candidate-selection",
            raw_input=raw,
            input_formats=formats,
            format_sources=format_sources,
        )

    selected, rule = _select_candidate(
        candidates,
        input_format=selected_format,
        source=source,
        preference=preference,
        format_sources=format_sources,
        prefer_day_first=prefer_day_first,
    )
    if selected:
        selected = _unique_candidates(selected)
        if len(selected) == 1:
            return DateResolution(
                value=selected[0].value,
                input_format=selected[0].input_format,
                candidates=candidates,
                source=source,
                explicit=True,
                historical=previous is not None,
                rule=rule,
                raw_input=raw,
                input_formats=formats,
                format_sources=format_sources,
            )

    if len(candidates) == 1:
        only_candidate = candidates[0]
        return DateResolution(
            value=only_candidate.value,
            input_format=only_candidate.input_format,
            candidates=candidates,
            source=source,
            explicit=False,
            historical=previous is not None,
            rule="only-match",
            raw_input=raw,
            input_formats=formats,
            format_sources=format_sources,
        )

    if allow_ambiguous:
        first_candidate = candidates[0]
        return DateResolution(
            value=first_candidate.value,
            input_format=first_candidate.input_format,
            candidates=candidates,
            source=source,
            explicit=False,
            ambiguous=True,
            historical=previous is not None,
            rule="first-allowed",
            raw_input=raw,
            input_formats=formats,
            format_sources=format_sources,
        )

    raise AmbiguousDateError(
        raw,
        candidates,
        input_formats=formats,
        source=source,
    )


def resolve_temporal(
    value,
    input_formats,
    *,
    parser,
    as_date=False,
    input_format=None,
    preferred_input_format=None,
    preferred_format=None,
    format_preference=None,
    prefer_day_first=False,
    source=None,
    format_sources=None,
    candidate_validator=None,
    group_validator=None,
    allow_ambiguous=False,
    candidate_index=None,
    candidate=None,
    selected_date=None,
):
    """Resolve one temporal input into a value and an audit record.

    ``parser`` must accept ``(value, input_format)`` and return a date or
    datetime. When several formats produce different values, the input is
    rejected with :class:`AmbiguousDateError` unless an explicit format, a
    source-to-format mapping, or a day/month preference selects one.
    """
    raw, selected_format, input_source, previous, input_preference = (
        _unwrap_selection(value)
    )
    formats = _coerce_formats(input_formats)
    format_sources = dict(format_sources or {})
    source = input_source if input_source is not None else source
    selected_format = selected_format or input_format
    preference = (
        preferred_input_format
        or preferred_format
        or format_preference
        or input_preference
    )

    if isinstance(previous, DateResolution):
        return _reuse_resolution(previous, as_date=as_date)

    direct_value = _coerce_temporal_value(raw, as_date=as_date)

    if isinstance(direct_value, datetime.date):
        return _direct_resolution(
            direct_value,
            selected_format=selected_format,
            source=source,
            previous=previous,
            formats=formats,
            format_sources=format_sources,
        )

    if raw in (None, ""):
        return _empty_resolution(
            raw,
            selected_format=selected_format,
            source=source,
            formats=formats,
            format_sources=format_sources,
        )

    raw_string = str(raw).strip()
    candidates = _parse_candidates(
        raw_string,
        formats,
        parser=parser,
        source=source,
    )
    candidates = _filter_candidates(
        candidates,
        candidate_validator,
        group_validator,
    )

    if not candidates:
        return _invalid_resolution(
            raw,
            source=source,
            formats=formats,
            format_sources=format_sources,
        )

    return _finalize_resolution(
        candidates,
        source=source,
        selected_format=selected_format,
        previous=previous,
        raw=raw,
        formats=formats,
        format_sources=format_sources,
        preference=preference,
        prefer_day_first=prefer_day_first,
        allow_ambiguous=allow_ambiguous,
        candidate_index=candidate_index,
        candidate=candidate,
        selected_date=selected_date,
    )


def resolve_date(value, input_formats, **kwargs):
    def parser(raw, input_format):
        return datetime.datetime.strptime(raw, input_format).date()

    return resolve_temporal(
        value,
        input_formats,
        parser=parser,
        as_date=True,
        **kwargs,
    )


def resolve_datetime(value, input_formats, **kwargs):
    def parser(raw, input_format):
        return datetime.datetime.strptime(raw, input_format)

    return resolve_temporal(
        value,
        input_formats,
        parser=parser,
        as_date=False,
        **kwargs,
    )


def parse_date_candidates(value, input_formats):
    def parser(raw, input_format):
        return datetime.datetime.strptime(raw, input_format).date()

    return _parse_candidates(str(value).strip(), input_formats, parser=parser)


def parse_datetime_candidates(value, input_formats):
    def parser(raw, input_format):
        return datetime.datetime.strptime(raw, input_format)

    return _parse_candidates(str(value).strip(), input_formats, parser=parser)


parse_date = resolve_date
parse_datetime = resolve_datetime
