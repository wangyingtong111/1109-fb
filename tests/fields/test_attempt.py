from tests.common import DummyPostData
from wtforms import validators
from wtforms.fields import FieldList
from wtforms.fields import FormField
from wtforms.fields import IntegerField
from wtforms.fields import StringField
from wtforms.fields.core import Attempt
from wtforms.form import Form


class OrderForm(Form):
    quantity = IntegerField(validators=[validators.NumberRange(min=1)])


def test_failed_attempt_keeps_last_valid_draft():
    """The read-only valid draft is not clobbered by an invalid attempt."""
    form = OrderForm(DummyPostData(quantity=["unknown"]), quantity=5)

    # Last valid data stays available for the "recent valid draft" reader.
    assert form.quantity.data == 5
    assert form.data == {"quantity": 5}

    # The operator's original text and the conversion error travel together.
    assert form.quantity.raw_data == ["unknown"]
    attempt = form.quantity.attempt
    assert isinstance(attempt, Attempt)
    assert attempt.raw_data == ["unknown"]
    assert attempt.data is None
    assert attempt.errors == ["Not a valid integer value."]
    assert attempt.valid is False
    assert attempt.present is True

    assert not form.validate()
    assert form.errors == {"quantity": ["Not a valid integer value."]}


def test_successful_attempt_promotes_new_draft():
    """A valid round replaces the draft; the previous receipt stays intact."""
    first = OrderForm(DummyPostData(quantity=["unknown"]), quantity=5)
    first_attempt = first.quantity.attempt
    assert first_attempt.valid is False

    second = OrderForm(DummyPostData(quantity=["8"]), quantity=5)
    assert second.quantity.data == 8
    assert second.quantity.attempt.data == 8
    assert second.quantity.attempt.errors == []
    assert second.quantity.attempt.valid is True
    assert second.validate()

    # The first round's receipt can still be inspected independently.
    assert first.quantity.data == 5
    assert first_attempt.raw_data == ["unknown"]
    assert first_attempt.errors == ["Not a valid integer value."]


def test_composite_rules_skip_invalid_round():
    """Outer/inline rules never run against stale data from a failed round."""
    combo_calls = 0

    class ComboForm(Form):
        quantity = IntegerField(
            default=5, validators=[validators.NumberRange(min=1)]
        )

        def validate_quantity(self, field):
            nonlocal combo_calls
            combo_calls += 1

    form = ComboForm(DummyPostData(quantity=["unknown"]))
    assert not form.validate()
    assert combo_calls == 0
    assert form.quantity.data == 5

    form = ComboForm(DummyPostData(quantity=["8"]))
    assert form.validate()
    assert combo_calls == 1


def test_omitted_field_inherits_draft_but_fresh_form_uses_default():
    post = DummyPostData(other=["x"])

    class DraftForm(Form):
        quantity = IntegerField(default=5)
        other = StringField()

    # The field is absent from the submission: old draft survives untouched.
    form = DraftForm(post, quantity=7)
    assert form.quantity.data == 7
    assert form.quantity.raw_data == []
    assert form.quantity.attempt.present is False
    assert form.quantity.attempt.valid is True

    # An explicitly submitted empty value counts as present (and fails).
    form = DraftForm(DummyPostData(quantity=[""]), quantity=7)
    assert form.quantity.data == 7
    assert form.quantity.attempt.present is True
    assert form.quantity.attempt.valid is False

    # A brand new form with no prior draft still uses the declared default.
    fresh = DraftForm()
    assert fresh.quantity.data == 5


def test_default_provider_called_once_and_receipts_are_stable():
    calls = 0

    def provider():
        nonlocal calls
        calls += 1
        return 5

    class ProviderForm(Form):
        quantity = IntegerField(default=provider)

    form = ProviderForm(DummyPostData(quantity=["unknown"]))
    assert calls == 1
    assert form.quantity.data == 5

    # Repeatedly reading receipts/data never re-invokes the provider.
    assert form.attempts["quantity"] is form.quantity.attempt
    assert form.attempts["quantity"] is form.quantity.attempt
    assert form.data == {"quantity": 5}
    assert form.quantity.attempt.errors == ["Not a valid integer value."]
    assert calls == 1


def test_rerender_keeps_error_path_and_raw_text():
    class Inner(Form):
        qty = IntegerField()

    class Outer(Form):
        inner = FormField(Inner)
        items = FieldList(IntegerField())

    form = Outer(
        DummyPostData(**{"inner-qty": ["bad"], "items-0": ["unknown"]}),
        items=[3],
    )
    assert not form.validate()

    # Nested paths remain stable so the display layer can key errors by name.
    assert form.errors["inner"] == {"qty": ["Not a valid integer value."]}
    assert form.errors["items"] == [["Not a valid integer value."]]
    assert form["inner"].form.qty.name == "inner-qty"
    assert form["items"][0].name == "items-0"

    # Re-rendering echoes the operator's text without extra stored state.
    assert form["items"][0]() == (
        '<input id="items-0" name="items-0" type="number" value="unknown">'
    )
    assert form["items"][0].raw_data == ["unknown"]
    assert form["items"][0].data == 3


def test_attempt_rebuilt_each_binding_round():
    form = OrderForm(DummyPostData(quantity=["unknown"]), quantity=5)
    failed = form.quantity.attempt

    form.process(DummyPostData(quantity=["8"]), quantity=5)
    assert form.quantity.attempt is not failed
    assert form.quantity.attempt.valid is True
    assert form.quantity.data == 8


def test_optional_still_allows_empty_failed_conversion():
    """Optional keeps its historical behaviour on empty, uncoercible input."""

    class OptionalForm(Form):
        quantity = IntegerField(validators=[validators.Optional()])

    form = OptionalForm(DummyPostData(quantity=[""]))
    assert form.quantity.attempt.valid is False
    assert form.validate()
    assert form.errors == {}


def test_later_validators_never_see_stale_value_after_failed_round():
    seen = []

    def record(form, field):
        seen.append(field.data)

    class StaleForm(Form):
        quantity = IntegerField(default=5, validators=[record])

    form = StaleForm(DummyPostData(quantity=["unknown"]))
    assert not form.validate()
    # The composite validator never observed the stale valid value 5.
    assert seen == []


def test_field_list_validators_skip_round_with_failed_entries():
    seen = []

    def list_validator(form, field):
        seen.append(len(field.entries))

    class ListForm(Form):
        items = FieldList(IntegerField(), validators=[list_validator])

    form = ListForm(DummyPostData(**{"items-0": ["bad"]}), items=[2])
    assert not form.validate()
    assert seen == []
    assert form.items[0].data == 2

    form = ListForm(DummyPostData(**{"items-0": ["4"]}), items=[2])
    assert form.validate()
    assert seen == [1]
