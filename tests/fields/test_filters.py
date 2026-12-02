import pytest

from tests.common import DummyPostData
from wtforms.fields import FormField
from wtforms.fields import StringField
from wtforms.form import Form


class F(Form):
    a = StringField(default=" hello", filters=[lambda x: x.strip()])
    b = StringField(default="42", filters=[int, lambda x: -x])


def test_working():
    form = F()
    assert form.a.data == "hello"
    assert form.b.data == -42
    assert form.validate()


def test_failure():
    form = F(DummyPostData(a=["  foo bar  "], b=["hi"]))
    assert form.a.data == "foo bar"
    assert form.b.data == "hi"
    assert len(form.b.process_errors) == 1
    assert not form.validate()


def test_extra():
    class F(Form):
        a = StringField(default=" hello ")
        b = StringField(default="42")

    def filter_a(value):
        return value.strip()

    def filter_b(value):
        return -int(value)

    form = F(extra_filters={"a": [filter_a], "b": [filter_b]})
    assert "hello" == form.a.data
    assert -42 == form.b.data
    assert form.validate()


def test_inline():
    class F(Form):
        a = StringField(default=" hello ")
        b = StringField(default="42")

        def filter_a(self, value):
            return value.strip()

        def filter_b(self, value):
            return -int(value)

    form = F()
    assert "hello" == form.a.data
    assert -42 == form.b.data
    assert form.validate()


def test_extra_filters_shared_config_not_mutated():
    def config_filter(value):
        return value + "-cfg"

    shared = {"a": [config_filter]}

    class FA(Form):
        a = StringField(default="x")

        def filter_a(self, value):
            return value + "-A"

    class FB(Form):
        a = StringField(default="x")

        def filter_a(self, value):
            return value + "-B"

    form_a = FA(extra_filters=shared)
    form_b = FB(extra_filters=shared)

    assert form_a.a.data == "x-cfg-A"
    assert form_b.a.data == "x-cfg-B"
    assert shared == {"a": [config_filter]}


def test_extra_filters_duplicates_run_in_order():
    def tag(value):
        return value + "!"

    class F(Form):
        a = StringField(default="x")

    form = F(extra_filters={"a": [tag, tag]})
    assert form.a.data == "x!!"


def test_extra_filters_nested_formfield():
    class Inner(Form):
        a = StringField(default="x")
        b = StringField(default="y")

    class Outer(Form):
        sub = FormField(Inner)
        c = StringField(default="z")

    def f1(value):
        return value + "-1"

    def f2(value):
        return value + "-2"

    rules = {"sub": {"a": [f1]}, "c": [f2]}
    form = Outer(extra_filters=rules)

    assert form.sub.form.a.data == "x-1"
    assert form.sub.form.b.data == "y"
    assert form.c.data == "z-2"
    assert rules == {"sub": {"a": [f1]}, "c": [f2]}

    # Processing again rebuilds from the declaration, no accumulation.
    form.process(extra_filters=rules)
    assert form.sub.form.a.data == "x-1"
    assert form.c.data == "z-2"


def test_extra_filters_nested_deep_path():
    class Deep(Form):
        a = StringField(default="x")

    class Mid(Form):
        deep = FormField(Deep)

    class Outer(Form):
        mid = FormField(Mid)

    def f1(value):
        return value + "-1"

    form = Outer(extra_filters={"mid": {"deep": {"a": [f1]}}})
    assert form.mid.form.deep.form.a.data == "x-1"


def test_extra_filters_derived_config_for_precheck():
    def base(value):
        return value + "-base"

    def extra(value):
        return value + "-extra"

    class Inner(Form):
        a = StringField(default="in")

    class Outer(Form):
        sub = FormField(Inner)

    parent_rules = {"sub": {"a": [base, extra]}}

    # A precheck inherits the parent rules but explicitly removes one
    # item at the deep path, keeping the other filters at that level.
    precheck_rules = {
        "sub": {"a": [f for f in parent_rules["sub"]["a"] if f is not extra]}
    }

    precheck = Outer(extra_filters=precheck_rules)
    assert precheck.sub.form.a.data == "in-base"

    # The parent call continues with its own rules afterwards.
    form = Outer(extra_filters=parent_rules)
    assert form.sub.form.a.data == "in-base-extra"
    assert parent_rules == {"sub": {"a": [base, extra]}}


def test_extra_filters_same_filter_at_two_paths():
    def tag(value):
        return value + "-T"

    class Inner(Form):
        a = StringField(default="in")

    class Outer(Form):
        sub = FormField(Inner)
        b = StringField(default="out")

    form = Outer(extra_filters={"sub": {"a": [tag]}, "b": [tag]})
    assert form.sub.form.a.data == "in-T"
    assert form.b.data == "out-T"


def test_extra_filters_failure_leaves_config_and_others_untouched():
    def boom(value):
        raise ValueError("nope")

    def ok(value):
        return value + "-ok"

    rules = {"a": [boom], "b": [ok]}

    class F(Form):
        a = StringField(default="x")
        b = StringField(default="y")

    form = F(extra_filters=rules)
    assert form.a.process_errors == ["nope"]
    assert form.b.data == "y-ok"
    assert rules == {"a": [boom], "b": [ok]}


def test_formfield_rejects_plain_filters():
    class Inner(Form):
        a = StringField()

    class Outer(Form):
        sub = FormField(Inner)

    with pytest.raises(TypeError, match="FormField cannot take filters"):
        Outer(extra_filters={"sub": [lambda x: x]})
