from __future__ import annotations

import itertools
from contextvars import ContextVar
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from wtforms.utils import unset_value

__all__ = [
    "GroupPopulateConflict",
    "GroupPopulateResult",
    "PopulateTransaction",
    "build_populate_plan",
    "group_populate",
    "record_attribute_write",
    "run_group_populate",
]


_transaction_var: ContextVar[PopulateTransaction | None] = ContextVar(
    "wtforms_populate_transaction", default=None
)
_MISSING = object()


class GroupPopulateError(ValueError):
    """Base class for errors raised by an explicit grouped populate."""


class GroupPopulateConflict(GroupPopulateError):
    """Raised before writing when aliased paths require different values."""

    def __init__(self, conflicts: list[tuple[Any, str, list[PlannedWrite]]]):
        self.conflicts = tuple(conflicts)
        details = []
        for target, attribute, writes in self.conflicts:
            location = f"{type(target).__name__}.{attribute}"
            paths = ", ".join(
                ".".join(str(part) for part in write.path) or "<root>"
                for write in writes
            )
            values = ", ".join(repr(write.value) for write in writes)
            details.append(f"{location} via {paths} received {values}")
        super().__init__(
            "Conflicting values were submitted for the same object attribute: "
            + "; ".join(details)
        )


@dataclass(frozen=True)
class PlannedWrite:
    target: Any
    name: str
    value: Any
    path: tuple[Any, ...]
    field: Any = None
    kind: str = "attribute"


@dataclass
class WriteRecord:
    target: Any
    name: str
    value: Any
    field: Any | None = None
    old_value: Any = _MISSING
    had_value: bool = True
    attempted: bool = False
    applied: bool = False
    duplicate: bool = False


@dataclass
class GroupPopulateResult:
    plan: list[PlannedWrite]
    transaction: PopulateTransaction

    @property
    def writes(self) -> list[WriteRecord]:
        return [record for record in self.transaction.records if record.applied]

    @property
    def duplicate_writes(self) -> list[WriteRecord]:
        return [record for record in self.transaction.records if record.duplicate]


def _values_equal(left: Any, right: Any) -> bool:
    if left is right:
        return True
    try:
        return bool(left == right)
    except Exception:
        return False


def _field_classes() -> tuple[type, type]:
    from wtforms.fields.form import FormField
    from wtforms.fields.list import FieldList

    return FormField, FieldList


def _resolve_form_field_target(field: Any, obj: Any, name: str) -> Any:
    candidate = getattr(obj, name, None)
    if candidate is None:
        if field._obj is None:
            raise TypeError(
                "populate_obj: cannot find a value to populate from"
                " the provided obj or input data/defaults"
            )
        candidate = field._obj
    return candidate


def _plan_form(
    form: Any, obj: Any, path: tuple[Any, ...], writes: list[PlannedWrite]
) -> None:
    fields = getattr(form, "_fields", None)
    if fields is None:
        return
    for field_name, field in fields.items():
        _plan_field(field, obj, field_name, path + (field_name,), writes)


def _plan_field(
    field: Any,
    obj: Any,
    name: str,
    path: tuple[Any, ...],
    writes: list[PlannedWrite],
) -> None:
    form_field_class, field_list_class = _field_classes()

    if isinstance(field, form_field_class):
        target = _resolve_form_field_target(field, obj, name)
        _plan_form(field.form, target, path, writes)
        writes.append(
            PlannedWrite(obj, name, target, path, field, kind="form-reference")
        )
    elif isinstance(field, field_list_class):
        _plan_field_list(field, obj, name, path, writes)
    else:
        writes.append(
            PlannedWrite(obj, name, getattr(field, "data", None), path, field)
        )


def _plan_field_list(
    field: Any,
    obj: Any,
    name: str,
    path: tuple[Any, ...],
    writes: list[PlannedWrite],
) -> None:
    form_field_class, _ = _field_classes()
    values = getattr(obj, name, None)
    try:
        value_iterator = iter(values)
    except TypeError:
        value_iterator = iter(())
    fallbacks = itertools.chain(value_iterator, itertools.repeat(None))
    output = []

    for index, (entry, fallback) in enumerate(
        zip(field.entries, fallbacks, strict=False)
    ):
        bound = getattr(entry, "object_data", unset_value)
        if bound is unset_value or bound is None or isinstance(bound, dict):
            entry_target = fallback
        else:
            entry_target = bound

        fake_obj = SimpleNamespace(data=entry_target)
        entry_path = path + (index,)
        _plan_field(entry, fake_obj, "data", entry_path, writes)

        if isinstance(entry, form_field_class):
            result = entry_target if entry_target is not None else entry._obj
        else:
            result = getattr(entry, "data", None)
        output.append(result)

    writes.append(
        PlannedWrite(obj, name, output, path, field, kind="collection")
    )


def build_populate_plan(form: Any, obj: Any) -> list[PlannedWrite]:
    """Build and validate the ordered attribute writes for a grouped form."""
    writes: list[PlannedWrite] = []
    _plan_form(form, obj, (), writes)

    groups: dict[tuple[int, str], list[PlannedWrite]] = {}
    for write in writes:
        if write.kind != "attribute":
            continue
        groups.setdefault((id(write.target), write.name), []).append(write)

    conflicts = []
    for group in groups.values():
        if len(group) > 1 and any(
            not _values_equal(group[0].value, write.value) for write in group[1:]
        ):
            conflicts.append((group[0].target, group[0].name, group))

    if conflicts:
        raise GroupPopulateConflict(conflicts)
    return writes


class PopulateTransaction:
    """Record attribute writes and restore their previous values on failure."""

    def __init__(self, *, deduplicate: bool = True):
        self.deduplicate = deduplicate
        self.records: list[WriteRecord] = []
        self.rollback_errors: list[BaseException] = []
        self._keys: dict[tuple[int, str], WriteRecord] = {}

    def write(
        self, target: Any, name: str, value: Any, field: Any = None
    ) -> None:
        key = (id(target), name)
        previous = self._keys.get(key)
        if previous is not None:
            if self.deduplicate and _values_equal(previous.value, value):
                self.records.append(
                    WriteRecord(
                        target,
                        name,
                        value,
                        field,
                        previous.old_value,
                        previous.had_value,
                        duplicate=True,
                    )
                )
                return
            raise GroupPopulateError(
                f"Conflicting grouped write to {type(target).__name__}.{name}: "
                f"{previous.value!r} followed by {value!r}"
            )

        try:
            old_value = getattr(target, name)
            had_value = True
        except AttributeError:
            old_value = _MISSING
            had_value = False

        record = WriteRecord(target, name, value, field, old_value, had_value)
        self.records.append(record)
        self._keys[key] = record
        record.attempted = True
        setattr(target, name, value)
        record.applied = True

    def rollback(self) -> None:
        for record in reversed(self.records):
            if record.duplicate or not record.attempted:
                continue
            try:
                if record.had_value:
                    setattr(record.target, record.name, record.old_value)
                else:
                    try:
                        delattr(record.target, record.name)
                    except AttributeError:
                        pass
            except Exception as exc:  # pragma: no cover - defensive restoration
                self.rollback_errors.append(exc)


def record_attribute_write(
    obj: Any, name: str, value: Any, field: Any = None
) -> None:
    transaction = _transaction_var.get()
    if transaction is None:
        setattr(obj, name, value)
        return
    transaction.write(obj, name, value, field)


def run_group_populate(form: Any, obj: Any) -> GroupPopulateResult:
    """Run ``form.populate_obj(obj)`` as one explicitly coordinated group."""
    plan = build_populate_plan(form, obj)
    transaction = PopulateTransaction()
    token = _transaction_var.set(transaction)
    try:
        form.populate_obj(obj)
    except BaseException as exc:
        transaction.rollback()
        for rollback_error in transaction.rollback_errors:
            try:
                exc.add_note(
                    f"Group populate rollback also failed: {rollback_error!r}"
                )
            except AttributeError:  # pragma: no cover - Python < 3.11
                pass
        raise
    finally:
        _transaction_var.reset(token)

    return GroupPopulateResult(plan=plan, transaction=transaction)


def group_populate(form: Any, obj: Any) -> GroupPopulateResult:
    """Public alias for :func:`run_group_populate`."""
    return run_group_populate(form, obj)
