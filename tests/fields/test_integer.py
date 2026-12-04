from tests.common import DummyPostData
from wtforms import validators
from wtforms.fields import IntegerField
from wtforms.form import Form


class F(Form):
    a = IntegerField()
    b = IntegerField(default=48)


def test_integer_field():
    form = F(DummyPostData(a=["v"], b=["-15"]))
    assert form.a.data is None
    assert form.a.raw_data == ["v"]
    assert form.a.attempt.raw_data == ["v"]
    assert form.a.attempt.data is None
    assert form.a.attempt.valid is False
    assert form.a.attempt.errors == ["Not a valid integer value."]
    assert form.a() == """<input id="a" name="a" type="number" value="v">"""
    assert form.b.data == -15
    assert form.b() == """<input id="b" name="b" type="number" value="-15">"""
    assert not form.a.validate(form)
    assert form.b.validate(form)
    form = F(DummyPostData(a=[], b=[""]))
    assert form.a.data is None
    assert form.a.raw_data == []
    # An invalid submission keeps the previously valid default draft.
    assert form.b.data == 48
    assert form.b.raw_data == [""]
    assert form.b.attempt.raw_data == [""]
    assert form.b.attempt.data is None
    assert form.b.attempt.valid is False
    assert not form.validate()
    assert len(form.b.process_errors) == 1
    assert len(form.b.errors) == 1
    form = F(b=9)
    assert form.b.data == 9
    assert form.a._value() == ""
    assert form.b._value() == "9"
    form = F(DummyPostData(), data=dict(b="v"))
    assert form.b.data is None
    assert form.a._value() == ""
    assert form.b._value() == ""
    assert not form.validate()
    assert len(form.b.process_errors) == 1
    assert len(form.b.errors) == 1


def test_invalid_submission_keeps_last_valid_draft():
    """The read-only valid draft survives an invalid conversion attempt."""

    class OrderForm(Form):
        quantity = IntegerField(validators=[validators.NumberRange(min=1)])

    # Start from the last validated draft of 5.
    form = OrderForm(DummyPostData(quantity=["unknown"]), quantity=5)
    assert form.quantity.data == 5
    assert form.quantity.raw_data == ["unknown"]
    assert form.quantity.attempt.raw_data == ["unknown"]
    assert form.quantity.attempt.data is None
    assert form.quantity.attempt.errors == ["Not a valid integer value."]
    assert form.quantity.attempt.valid is False
    assert not form.validate()

    # The valid draft is still 5; a fresh binding with 8 promotes it.
    form = OrderForm(DummyPostData(quantity=["8"]), quantity=5)
    assert form.quantity.data == 8
    assert form.quantity.attempt.data == 8
    assert form.quantity.attempt.errors == []
    assert form.quantity.attempt.valid is True
    assert form.validate()


def test_invalid_value_message():
    class F(Form):
        a = IntegerField(invalid_value_message="Enter a whole number.")

    form = F(DummyPostData(a=["x"]))
    assert not form.validate()
    assert form.a.errors == ["Enter a whole number."]


def test_invalid_value_type():
    """A non-string input gives a validation error instead of a TypeError."""

    class F(Form):
        a = IntegerField()

    form = F(DummyPostData(a={"not a": "integer"}))

    assert form.a.data is None
    assert not form.validate()
    assert form.a.errors == ["Not a valid integer value."]
