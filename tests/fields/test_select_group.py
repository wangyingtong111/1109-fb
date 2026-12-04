import json

import pytest

from tests.common import DummyPostData
from wtforms.fields import SelectChoice
from wtforms.fields import SelectField
from wtforms.fields import Selection
from wtforms.fields.choices import AmbiguousChoiceError
from wtforms.fields.choices import resolve_choice
from wtforms.form import Form


def make_form(choices, **kwargs):
    return type(
        "F",
        (Form,),
        {"shift": SelectField(coerce=int, choices=choices, **kwargs)},
    )


# Two groups each carry a value that coerces to the integer 7: the legacy
# string "07" in the morning group and the integer 7 in the evening group.
DUPLICATE_CHOICES = [
    SelectChoice("07", "Morning 07", optgroup="morning"),
    SelectChoice(7, "Evening 7", optgroup="evening"),
    SelectChoice("0", "Zero morning", optgroup="morning"),
    SelectChoice(0, "Zero evening", optgroup="evening"),
]


def selected_values(form):
    return [c.value for c in form.shift.iter_choices() if c.selected]


def test_explicit_source_saves_value_and_group():
    """A sourced selection stores the coerced value plus its source group."""
    form = make_form(DUPLICATE_CHOICES)(shift=Selection(7, "evening"))

    assert form.validate()
    assert form.shift.data == 7
    assert form.shift.source == "evening"
    assert selected_values(form) == [7]
    assert (
        '<option selected value="7">Evening 7</option>' in form.shift()
    )


def test_explicit_source_through_formdata():
    """A mapping payload carrying value + source is accepted over the wire."""
    form = make_form(DUPLICATE_CHOICES)(
        DummyPostData(shift=[{"value": 7, "source": "evening"}])
    )

    assert form.validate()
    assert form.shift.data == 7
    assert form.shift.source == "evening"
    assert selected_values(form) == [7]


def test_explicit_source_picks_the_string_option():
    """The morning group's string "07" is selected by its exact raw value."""
    form = make_form(DUPLICATE_CHOICES)(shift=Selection("07", "morning"))

    assert form.validate()
    assert form.shift.data == 7
    assert form.shift.source == "morning"
    assert selected_values(form) == ["07"]


def test_bare_value_keeps_legacy_duplicate_selection():
    """Without a source group every coerced match stays selected, and no
    source group is claimed."""
    form = make_form(DUPLICATE_CHOICES)(DummyPostData(shift=["7"]))

    assert form.validate()
    assert form.shift.data == 7
    assert form.shift.source is None
    assert sorted(selected_values(form), key=str) == ["07", 7]


def test_bare_value_with_duplicates_is_ambiguous_in_strict_mode():
    """A strict, ungrouped submission reports the two interpretable options."""
    form = make_form(DUPLICATE_CHOICES, strict_groups=True)(
        DummyPostData(shift=["7"])
    )

    assert not form.validate()
    assert list(form.errors) == ["shift"]
    assert form.errors["shift"] == form.shift.errors
    assert "more than one group" in form.shift.errors[0]
    assert form.shift.data == 7
    assert form.shift.source is None


def test_strict_mode_accepts_a_sourced_selection():
    """Naming the source group resolves the ambiguity even in strict mode."""
    form = make_form(DUPLICATE_CHOICES, strict_groups=True)(
        shift=Selection("07", "morning")
    )

    assert form.validate()
    assert form.shift.data == 7
    assert form.shift.source == "morning"
    assert selected_values(form) == ["07"]


def test_sourced_selection_cannot_cross_groups():
    """A morning-only license cannot be satisfied by the evening option,
    even though both coerce to 7."""
    form = make_form(DUPLICATE_CHOICES)(shift=Selection(7, "morning"))

    assert not form.validate()
    assert form.shift.errors == ["Not a valid choice."]
    assert selected_values(form) == []


def test_unknown_group_is_rejected():
    form = make_form(DUPLICATE_CHOICES)(shift=Selection(7, "weekend"))

    assert not form.validate()
    assert form.shift.errors == ["Not a valid choice."]
    assert selected_values(form) == []


def test_zero_values_remain_supported():
    """Falsy zero is still a valid selection, grouped or bare."""
    bare = make_form(DUPLICATE_CHOICES)(DummyPostData(shift=["0"]))
    assert bare.validate()
    assert bare.shift.data == 0
    assert sorted(selected_values(bare), key=str) == ["0", 0]

    grouped = make_form(DUPLICATE_CHOICES)(shift=Selection(0, "evening"))
    assert grouped.validate()
    assert grouped.shift.data == 0
    assert grouped.shift.source == "evening"
    assert selected_values(grouped) == [0]


def test_historical_bare_value_echoes_without_fabricated_source():
    """A stored value with no source group round-trips through the legacy
    entry and never pretends to be a new-rule selection."""
    form = make_form(DUPLICATE_CHOICES)(shift=7)

    assert form.shift.data == 7
    assert form.shift.source is None
    assert form.validate()
    assert sorted(selected_values(form), key=str) == ["07", 7]


def test_removing_one_option_keeps_the_other_group_usable():
    """Taking one candidate away leaves the other group working and never
    leaks into the already-bound form."""
    bound = make_form(DUPLICATE_CHOICES)(shift=Selection(7, "evening"))

    without_evening = [
        c for c in DUPLICATE_CHOICES
        if not (c.optgroup == "evening" and c.value == 7)
    ]
    other = make_form(without_evening)(DummyPostData(shift=["07"]))
    assert other.validate()
    assert selected_values(other) == ["07"]

    # The first form keeps its own evening binding and choice snapshot.
    assert bound.validate()
    assert bound.shift.source == "evening"
    assert selected_values(bound) == [7]


def test_submission_result_is_json_serializable():
    form = make_form(DUPLICATE_CHOICES)(shift=Selection(7, "evening"))
    form.validate()

    payload = {
        "data": form.data,
        "source": form.shift.source,
        "errors": form.errors,
    }
    assert json.loads(json.dumps(payload)) == {
        "data": {"shift": 7},
        "source": "evening",
        "errors": {},
    }
    assert json.loads(json.dumps(list(Selection(7, "evening")))) == [7, "evening"]


def test_rendered_groups_carry_only_the_bound_selection():
    """``iter_groups`` marks exactly the bound option inside its group."""
    form = make_form(DUPLICATE_CHOICES)(shift=Selection(7, "evening"))
    assert form.validate()

    marked = {
        (group, choice.value)
        for group, choices in form.shift.iter_groups()
        for choice in choices
        if choice.selected
    }
    assert marked == {("evening", 7)}


def test_sourced_selection_works_with_callable_choices():
    """The group-aware path also applies when choices resolve lazily."""

    def choices(form, field):
        return DUPLICATE_CHOICES

    form = type(
        "F",
        (Form,),
        {"shift": SelectField(coerce=int, choices=choices)},
    )(shift=Selection(7, "evening"))

    assert form.validate()
    assert form.shift.data == 7
    assert form.shift.source == "evening"
    assert selected_values(form) == [7]


def test_sourced_default_is_applied():
    form = type(
        "F",
        (Form,),
        {
            "shift": SelectField(
                coerce=int,
                choices=DUPLICATE_CHOICES,
                default=Selection(7, "evening"),
            )
        },
    )()

    assert form.shift.data == 7
    assert form.shift.source == "evening"
    assert form.validate()
    assert selected_values(form) == [7]


def test_source_is_kept_when_choice_validation_is_disabled():
    form = make_form(DUPLICATE_CHOICES, validate_choice=False)(
        shift=Selection(7, "evening")
    )

    assert form.validate()
    assert form.shift.data == 7
    assert form.shift.source == "evening"
    assert selected_values(form) == [7]


def test_resolve_choice_matches_within_named_group():
    assert (
        resolve_choice(Selection("07", "morning"), DUPLICATE_CHOICES, int).optgroup
        == "morning"
    )
    assert (
        resolve_choice(Selection(7, "evening"), DUPLICATE_CHOICES, int).optgroup
        == "evening"
    )


def test_resolve_choice_rejects_cross_group_value():
    with pytest.raises(ValueError):
        resolve_choice(Selection(7, "morning"), DUPLICATE_CHOICES, int)


def test_resolve_choice_strict_reports_ambiguity():
    with pytest.raises(AmbiguousChoiceError):
        resolve_choice(Selection(7), DUPLICATE_CHOICES, int, strict=True)


def test_resolve_choice_lenient_returns_a_candidate():
    choice = resolve_choice(Selection(7), DUPLICATE_CHOICES, int)
    assert choice.optgroup == "morning"


def test_resolve_choice_accepts_mapping_and_plain_value():
    choice = resolve_choice(
        {"value": 7, "source": "evening"}, DUPLICATE_CHOICES, int
    )
    assert choice.optgroup == "evening"

    plain = resolve_choice(7, DUPLICATE_CHOICES, int)
    assert plain.value == "07"


def test_resolve_choice_raises_on_uncoercible_value():
    with pytest.raises(ValueError):
        resolve_choice(Selection("nope", "evening"), DUPLICATE_CHOICES, int)
