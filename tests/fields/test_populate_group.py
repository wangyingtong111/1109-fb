import traceback
from types import SimpleNamespace as NS

import pytest

from tests.common import DummyPostData
from wtforms import FieldList
from wtforms import Form
from wtforms import FormField
from wtforms import GroupPopulateConflict
from wtforms import StringField
from wtforms import group_populate


class Member:
    def __init__(self, role="old", *, held=False):
        self._role = role
        self.held = held
        self.note = "unchanged"
        self.role_writes = 0
        self.role_values = []

    @property
    def role(self):
        return self._role

    @role.setter
    def role(self, value):
        self.role_writes += 1
        self.role_values.append(value)
        if self.held and isinstance(value, str) and value.startswith("new"):
            raise ValueError("needs review")
        self._role = value


class RoleForm(Form):
    role = StringField()


class CommitteeForm(Form):
    a = FormField(RoleForm)
    b = FormField(RoleForm)


def make_failed_submission():
    first = Member()
    second = Member(held=True)
    model = NS(a=first, b=second)
    form = CommitteeForm(
        data={"a": {"role": "new"}, "b": {"role": "new"}}
    )
    return form, model, first, second


def test_group_populate_rolls_back_every_existing_reference():
    form, model, first, second = make_failed_submission()

    with pytest.raises(ValueError, match="needs review") as exc_info:
        form.populate_obj(model, group=True)

    assert exc_info.value.args == ("needs review",)
    assert model.a is first
    assert model.b is second
    assert model.a.role == "old"
    assert model.b.role == "old"
    assert first.role == "old"
    assert second.role == "old"
    assert first.note == "unchanged"
    assert second.note == "unchanged"
    assert first.role_values == ["new", "old"]
    assert second.role_values == ["new", "old"]

    frames = traceback.extract_tb(exc_info.value.__traceback__)
    assert any(frame.name == "role" for frame in frames)
    assert any(
        frame.name == "populate_obj" and frame.filename.endswith("core.py")
        for frame in frames
    )


def test_failed_group_can_be_resubmitted_on_same_instances_and_form():
    form, model, first, second = make_failed_submission()

    with pytest.raises(ValueError, match="needs review"):
        form.populate_group_obj(model)

    second.held = False
    result = form.populate_obj(model, atomic=True)

    assert result.writes
    assert model.a is first
    assert model.b is second
    assert first.role == "new"
    assert second.role == "new"
    assert first.role_values[-1] == "new"
    assert second.role_values[-1] == "new"


def test_top_level_group_populate_alias_works():
    form, model, first, second = make_failed_submission()
    second.held = False

    result = group_populate(form, model)

    assert model.a is first
    assert model.b is second
    assert first.role == "new"
    assert second.role == "new"
    assert len(result.writes) >= 4


@pytest.mark.parametrize(
    "option",
    [
        {"group": True},
        {"atomic": True},
        {"transactional": True},
        {"transaction": True},
        {"group_write": True},
        {"atomic_write": True},
        {"use_transaction": True},
        {"batch": True},
    ],
)
def test_explicit_switch_aliases_enable_group_writeback(option):
    first = Member()
    second = Member()
    model = NS(a=first, b=second)
    form = CommitteeForm(
        data={"a": {"role": "new"}, "b": {"role": "new"}}
    )

    form.populate_obj(model, **option)

    assert first.role == "new"
    assert second.role == "new"
    assert model.a is first
    assert model.b is second


def test_default_populate_obj_still_writes_field_by_field():
    first = Member()
    second = Member(held=True)
    model = NS(a=first, b=second)
    form = CommitteeForm(
        data={"a": {"role": "new"}, "b": {"role": "new"}}
    )

    with pytest.raises(ValueError, match="needs review"):
        form.populate_obj(model)

    assert first.role == "new"
    assert second.role == "old"
    assert model.a is first
    assert model.b is second
    assert first.role_values == ["new"]
    assert second.role_values == ["new"]


def test_aliased_paths_with_equal_value_write_shared_object_once():
    shared = Member()
    model = NS(a=shared, b=shared)
    form = CommitteeForm(
        data={"a": {"role": "new"}, "b": {"role": "new"}}
    )

    result = form.populate_obj(model, group=True)

    assert shared.role == "new"
    assert model.a is shared
    assert model.b is shared
    assert shared.role_writes == 1
    assert len(result.duplicate_writes) == 1
    role_writes = [
        record
        for record in result.writes
        if record.target is shared and record.name == "role"
    ]
    assert len(role_writes) == 1


def test_aliased_conflicting_values_are_reported_before_first_write():
    shared = Member()
    model = NS(a=shared, b=shared)
    form = CommitteeForm(
        data={"a": {"role": "new"}, "b": {"role": "term"}}
    )

    with pytest.raises(GroupPopulateConflict) as exc_info:
        form.populate_obj(model, group=True)

    message = str(exc_info.value)
    assert "a.role" in message
    assert "b.role" in message
    assert "'new'" in message
    assert "'term'" in message
    assert shared.role == "old"
    assert shared.role_writes == 0
    assert model.a is shared
    assert model.b is shared


class SharedNestedCommitteeForm(Form):
    members = FieldList(FormField(RoleForm))
    chair = FormField(RoleForm)


def test_nested_detail_and_second_path_alias_deduplicates():
    shared = Member()
    model = NS(members=[shared], chair=shared)
    form = SharedNestedCommitteeForm(
        DummyPostData(
            {
                "members-0-role": "new",
                "chair-role": "new",
            }
        ),
        obj=model,
    )

    result = form.populate_obj(model, group=True)

    assert model.members[0] is shared
    assert model.chair is shared
    assert shared.role == "new"
    assert shared.role_writes == 1
    assert result.duplicate_writes


class TwoAliasListsForm(Form):
    first = FieldList(FormField(RoleForm))
    second = FieldList(FormField(RoleForm))


def test_two_nested_detail_paths_aliasing_one_object_write_once():
    shared = Member()
    model = NS(first=[shared], second=[shared])
    form = TwoAliasListsForm(
        DummyPostData(
            {
                "first-0-role": "new",
                "second-0-role": "new",
            }
        ),
        obj=model,
    )

    result = form.populate_obj(model, group=True)

    assert model.first[0] is shared
    assert model.second[0] is shared
    assert shared.role == "new"
    assert shared.role_writes == 1
    assert len(result.duplicate_writes) == 1


class DefaultMemberForm(Form):
    role = StringField()


class DefaultRowsForm(Form):
    members = FieldList(FormField(DefaultMemberForm, default=Member))


def test_only_new_rows_use_default_factory_and_existing_rows_keep_identity():
    existing = Member(role="old-first")
    model = NS(members=[existing])
    form = DefaultRowsForm(
        DummyPostData(
            {
                "members-0-role": "new-first",
                "members-1-role": "new-second",
            }
        ),
        obj=model,
    )

    form.populate_obj(model, group=True)

    new_row = form.members.entries[1]._obj
    assert isinstance(new_row, Member)
    assert len(model.members) == 2
    assert model.members[0] is existing
    assert model.members[0].role == "new-first"
    assert model.members[1] is new_row
    assert new_row.role == "new-second"
    assert existing.note == "unchanged"
    assert new_row.note == "unchanged"


def test_failed_nested_group_restores_existing_collection_row():
    existing = Member(role="old-first", held=True)
    model = NS(members=[existing])
    form = DefaultRowsForm(
        DummyPostData(
            {
                "members-0-role": "new-first",
                "members-1-role": "new-second",
            }
        ),
        obj=model,
    )

    with pytest.raises(ValueError, match="needs review"):
        form.populate_obj(model, group=True)

    assert model.members == [existing]
    assert model.members[0] is existing
    assert existing.role == "old-first"
    assert existing.role_values == ["new-first", "old-first"]


class PropertyContainer:
    def __init__(self, values):
        self._values = dict(values)
        self.untracked = "keep"

    @property
    def committee(self):
        return NS(**self._values) if self._values else NS()

    @committee.setter
    def committee(self, value):
        self._values = vars(value)


class DetailForm(Form):
    role = StringField()
    term = StringField()


class PropertyRootForm(Form):
    committee = FormField(DetailForm)


def test_group_populate_supports_property_backed_form_field():
    container = PropertyContainer({"role": "old", "term": "one year"})
    form = PropertyRootForm(
        data={"committee": {"role": "new", "term": "two years"}}
    )

    form.populate_obj(container, group=True)

    assert container._values == {"role": "new", "term": "two years"}
    assert container.committee.role == "new"
    assert container.committee.term == "two years"
    assert container.untracked == "keep"


class AddressForm(Form):
    street = StringField()


class AddressListForm(Form):
    addresses = FieldList(FormField(AddressForm))


def test_group_populate_preserves_sparse_field_list_identity_alignment():
    first = NS(street="A street")
    second = NS(street="B street")
    third = NS(street="C street")
    user = NS(addresses=[first, second, third])
    form = AddressListForm(
        DummyPostData(
            {
                "addresses-0-street": "A updated",
                "addresses-2-street": "C updated",
            }
        ),
        obj=user,
    )

    form.populate_obj(user, group=True)

    assert user.addresses[0] is first
    assert user.addresses[1] is third
    assert [address.street for address in user.addresses] == [
        "A updated",
        "C updated",
    ]
    assert second.street == "B street"
    assert second not in user.addresses


class StringListForm(Form):
    names = FieldList(StringField())


def test_group_populate_supports_plain_field_list():
    model = NS(names=["old-one", "old-two"])
    form = StringListForm(
        DummyPostData({"names-0": "new-one", "names-1": "new-two"}),
        obj=model,
    )

    form.populate_obj(model, group=True)

    assert model.names == ["new-one", "new-two"]
