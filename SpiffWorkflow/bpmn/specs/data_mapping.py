# Copyright (C) 2026 Sartography
#
# This file is part of SpiffWorkflow.
#
# SpiffWorkflow is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public
# License as published by the Free Software Foundation; either
# version 3.0 of the License, or (at your option) any later version.
#
# SpiffWorkflow is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
# Lesser General Public License for more details.
#
# You should have received a copy of the GNU Lesser General Public
# License along with this library; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA
# 02110-1301  USA

"""Declarative data mappings for sub-workflow tasks.

The classes in this module describe which values a called process is allowed
to return to its parent.  The important distinction from a plain dictionary
update is that each target is evaluated against the value the parent had when
the child started and the parent's value when the child finished.
"""

from copy import deepcopy


class _ExplicitClear:
    """Marker used by a child to explicitly remove a value.

    ``None`` is a valid business value.  Therefore, a sentinel is needed when
    a child wants to distinguish "clear this field" from "set this field to
    null".  Mappings also have a ``clear_on_none`` option for APIs that use
    ``None`` as their clear signal.
    """

    __slots__ = ()

    def __repr__(self):
        return "CLEAR"

    def __str__(self):
        return "CLEAR"

    def __bool__(self):
        return False

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


CLEAR = _ExplicitClear()
DELETE = CLEAR


_MISSING = object()
_CONFLICT_POLICIES = {
    "ask",
    "base",
    "child",
    "child_wins",
    "clear",
    "conflict",
    "delete",
    "error",
    "keep_parent",
    "last_write_wins",
    "manual",
    "overwrite",
    "parent",
    "parent_wins",
    "raise",
    "remove",
    "revert",
    "suspend",
}


def _normalise_policy(policy):
    if policy is None:
        return "suspend"
    if callable(policy):
        return policy
    value = str(policy).lower().replace("-", "_")
    if value not in _CONFLICT_POLICIES:
        raise ValueError(f"Unknown output conflict policy '{policy}'")
    if value in ("child_wins", "last_write_wins", "overwrite"):
        return "child"
    if value in ("parent_wins", "keep_parent"):
        return "parent"
    if value in ("ask", "conflict", "manual"):
        return "suspend"
    if value in ("raise",):
        return "error"
    if value in ("remove", "delete"):
        return "clear"
    if value in ("revert",):
        return "base"
    return value


class DataInputMapping:
    """Map a parent value to a child value before a sub-workflow starts."""

    def __init__(self, target=None, source=None, *, alias=None, required=True, default=_MISSING, **kwargs):
        if target is None:
            target = kwargs.pop("name", None)
        if source is None and alias is not None:
            source = alias
        if target is None and source is not None:
            target = source
        if source is None:
            source = target
        if target is None or source is None:
            raise ValueError("A data input mapping requires a source and a target")
        self.target = target
        self.source = source
        self.required = required
        self.default = default

    @property
    def alias(self):
        return self.source

    @property
    def has_default(self):
        return self.default is not _MISSING

    def to_dict(self):
        dct = {
            "target": self.target,
            "source": self.source,
            "required": self.required,
        }
        if self.default is not _MISSING:
            dct["default"] = deepcopy(self.default)
        return dct

    @classmethod
    def from_dict(cls, dct):
        dct = dict(dct)
        return cls(**dct)

    def __repr__(self):
        return f"DataInputMapping(source={self.source!r}, target={self.target!r})"


class DataOutputMapping:
    """Describe one value returned by a called process.

    Parameters:
        target: the field in the parent application.
        source: the field in the child process.  Defaults to ``target``.
        alias: an alternative spelling for ``source``.
        clear: explicitly remove ``target`` when the child completes.
        clear_on_none: treat a present child value of ``None`` as an explicit
            clear.  Without this flag, ``None`` is copied as a normal value.
        on_conflict: what to do when both parent and child changed the field
            to different values.  ``suspend`` (the default) leaves the parent
            task waiting for a caller decision.  Valid values are ``suspend``,
            ``parent``, ``child``, ``base``, ``clear`` and ``error``.  A
            callable may also be supplied; it receives
            ``(base, parent, child, intent)`` and returns one of those values
            or a replacement value.
    """

    def __init__(
        self,
        target=None,
        source=None,
        *,
        alias=None,
        clear=False,
        delete=None,
        clear_on_none=False,
        on_conflict=None,
        conflict=None,
        **kwargs,
    ):
        if target is None:
            target = kwargs.pop("name", None)
        if source is None and alias is not None:
            source = alias
        if target is None and source is not None:
            target = source
        if source is None:
            source = target
        if target is None or source is None:
            raise ValueError("A data output mapping requires a source and a target")
        if delete is not None:
            clear = delete
        self.target = target
        self.source = source
        self.clear = bool(clear)
        self.clear_on_none = bool(clear_on_none)
        policy = conflict if conflict is not None else on_conflict
        self.explicit_on_conflict = policy is not None
        self.on_conflict = _normalise_policy(policy)

    @property
    def alias(self):
        return self.source

    @property
    def delete(self):
        return self.clear

    def replaced_target(self, target):
        return DataOutputMapping(
            target=target,
            source=self.source,
            clear=self.clear,
            clear_on_none=self.clear_on_none,
            on_conflict=self.on_conflict,
        )

    def with_default_policy(self, default_conflict_policy):
        if self.explicit_on_conflict or default_conflict_policy is None:
            return self
        return DataOutputMapping(
            target=self.target,
            source=self.source,
            clear=self.clear,
            clear_on_none=self.clear_on_none,
            on_conflict=default_conflict_policy,
        )

    def to_dict(self):
        policy = self.on_conflict if isinstance(self.on_conflict, str) else "suspend"
        return {
            "target": self.target,
            "source": self.source,
            "clear": self.clear,
            "clear_on_none": self.clear_on_none,
            "on_conflict": policy,
        }

    @classmethod
    def from_dict(cls, dct):
        return cls(**dict(dct))

    def __repr__(self):
        return (
            f"DataOutputMapping(source={self.source!r}, target={self.target!r}, "
            f"clear={self.clear!r}, on_conflict={self.on_conflict!r})"
        )


class DataOutputContract:
    """A collection of output mappings and their default conflict policy."""

    def __init__(self, mappings=None, *, default_conflict_policy="suspend"):
        self.default_conflict_policy = _normalise_policy(default_conflict_policy)
        self.mappings = normalise_output_mappings(mappings, self.default_conflict_policy)

    def __iter__(self):
        return iter(self.mappings)

    def __len__(self):
        return len(self.mappings)

    def to_dict(self):
        policy = self.default_conflict_policy if isinstance(self.default_conflict_policy, str) else "suspend"
        return {
            "mappings": [mapping.to_dict() for mapping in self.mappings],
            "default_conflict_policy": policy,
        }

    @classmethod
    def from_dict(cls, dct):
        return cls(**dict(dct))


OutputMapping = DataOutputMapping
InputMapping = DataInputMapping
OutputContract = DataOutputContract
CallActivityOutputMapping = DataOutputMapping
CallActivityOutputContract = DataOutputContract


def normalise_output_mappings(mappings, default_conflict_policy="suspend"):
    """Return a list of :class:`DataOutputMapping` instances.

    A mapping may be supplied as a mapping class, a dictionary, a string
    (target and source are the same), or a ``(target, source)`` tuple.
    """

    if mappings is None:
        return []
    if isinstance(mappings, DataOutputContract):
        mappings = mappings.mappings
    elif isinstance(mappings, dict) and (
        "mappings" in mappings or "default_conflict_policy" in mappings
    ):
        mappings = mappings.get("mappings", [])
    if isinstance(mappings, dict):
        mappings = list(mappings.items())
    elif isinstance(mappings, (str, DataOutputMapping)):
        mappings = [mappings]
    elif isinstance(mappings, tuple) and len(mappings) > 0 and isinstance(mappings[0], str):
        mappings = [mappings]

    result = []
    for item in mappings:
        if isinstance(item, DataOutputMapping):
            result.append(item.with_default_policy(default_conflict_policy))
        elif isinstance(item, str):
            result.append(DataOutputMapping(target=item, source=item, on_conflict=default_conflict_policy))
        elif isinstance(item, dict):
            dct = dict(item)
            dct.setdefault("on_conflict", default_conflict_policy)
            result.append(DataOutputMapping(**dct))
        elif isinstance(item, tuple):
            if len(item) == 2:
                target, source = item
                if isinstance(source, DataOutputMapping):
                    result.append(source.replaced_target(target).with_default_policy(default_conflict_policy))
                elif isinstance(source, dict):
                    dct = dict(source)
                    dct.setdefault("target", target)
                    dct.setdefault("on_conflict", default_conflict_policy)
                    result.append(DataOutputMapping(**dct))
                elif source is None:
                    result.append(DataOutputMapping(
                        target=target,
                        source=target,
                        clear_on_none=True,
                        on_conflict=default_conflict_policy,
                    ))
                else:
                    result.append(DataOutputMapping(
                        target=target,
                        source=source,
                        on_conflict=default_conflict_policy,
                    ))
            elif len(item) == 3:
                target, source, policy = item
                result.append(DataOutputMapping(target=target, source=source, on_conflict=policy))
            else:
                raise ValueError(f"Invalid output mapping tuple: {item!r}")
        else:
            raise ValueError(f"Invalid output mapping: {item!r}")
    return result


def normalise_input_mappings(mappings):
    if mappings is None:
        return []
    if isinstance(mappings, dict):
        mappings = list(mappings.items())
    elif isinstance(mappings, (str, DataInputMapping)):
        mappings = [mappings]
    elif isinstance(mappings, tuple) and len(mappings) > 0 and isinstance(mappings[0], str):
        mappings = [mappings]

    result = []
    for item in mappings:
        if isinstance(item, DataInputMapping):
            result.append(item)
        elif isinstance(item, str):
            result.append(DataInputMapping(target=item, source=item))
        elif isinstance(item, dict):
            result.append(DataInputMapping(**dict(item)))
        elif isinstance(item, tuple):
            if len(item) != 2:
                raise ValueError(f"Invalid input mapping tuple: {item!r}")
            target, source = item
            if isinstance(source, DataInputMapping):
                result.append(DataInputMapping(
                    target=target,
                    source=source.source,
                    required=source.required,
                    default=source.default,
                ))
            elif isinstance(source, dict):
                dct = dict(source)
                dct.setdefault("target", target)
                result.append(DataInputMapping(**dct))
            else:
                result.append(DataInputMapping(target=target, source=source))
        else:
            raise ValueError(f"Invalid input mapping: {item!r}")
    return result


def normalise_output_contract(value, default_conflict_policy="suspend"):
    if value is None:
        return None, default_conflict_policy
    if isinstance(value, DataOutputContract):
        return value.mappings, value.default_conflict_policy
    if isinstance(value, dict) and (
        "mappings" in value or "default_conflict_policy" in value
    ):
        contract = DataOutputContract.from_dict(value)
        return contract.mappings, contract.default_conflict_policy
    return normalise_output_mappings(value, default_conflict_policy), default_conflict_policy


def _snapshot(data, key):
    if key in data:
        return {"present": True, "value": deepcopy(data[key])}
    return {"present": False, "value": None}


def _same_snapshot(left, right):
    if left["present"] != right["present"]:
        return False
    if not left["present"]:
        return True
    return _same_value(left["value"], right["value"])


def _same_value(left, right):
    try:
        result = left == right
        if isinstance(result, bool):
            return result
        return bool(result.all()) if hasattr(result, "all") else bool(result)
    except Exception:
        return False


def _storage_safe(value):
    if value is CLEAR:
        return {"$spiff_clear": True}
    if isinstance(value, dict):
        return {key: _storage_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_storage_safe(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_storage_safe(item) for item in value)
    return deepcopy(value)


def _child_intent(mapping, child_data):
    if mapping.clear:
        return {
            "present": False,
            "value": None,
            "is_set": False,
            "clear": True,
            "changed": True,
        }
    if mapping.source not in child_data:
        return {
            "present": False,
            "value": None,
            "is_set": False,
            "clear": False,
            "changed": False,
        }

    value = child_data[mapping.source]
    if value is CLEAR:
        return {
            "present": True,
            "value": None,
            "is_set": False,
            "clear": True,
            "changed": True,
        }
    if value is None and mapping.clear_on_none:
        return {
            "present": True,
            "value": None,
            "is_set": False,
            "clear": True,
            "changed": True,
        }
    return {
        "present": True,
        "value": deepcopy(value),
        "is_set": True,
        "clear": False,
        "changed": None,
    }


def _action_for_value(present, value):
    if present:
        return {"action": "set", "value": deepcopy(value)}
    return {"action": "clear", "value": None}


def _action_for_child(child):
    if child.get("clear"):
        return {"action": "clear", "value": None}
    return {"action": "set", "value": deepcopy(child.get("value"))}


def _policy_choice(policy, record):
    if callable(policy):
        choice = policy(record["base"], record["parent"], record["child"], record)
        if isinstance(choice, tuple):
            choice, value = choice
            if choice == "value":
                return {"action": "set", "value": deepcopy(value)}
        if choice not in ("parent", "child", "base", "clear", "suspend", "error"):
            return {"action": "set", "value": deepcopy(choice)}
        return choice
    return policy


def evaluate_output_mappings(mappings, base_data, parent_data, child_data, default_conflict_policy="suspend"):
    """Evaluate mappings against start, parent, and child snapshots.

    Returns a tuple ``(records, pending, conflicts)``.  ``records`` is the
    audit trail for every declared output.  ``pending`` contains the values
    that would be written to the parent (including values that can be applied
    immediately when there are no conflicts).  ``conflicts`` contains only
    fields that require a caller decision.
    """

    records = []
    pending = {}
    conflicts = {}
    for mapping in mappings:
        base = _snapshot(base_data, mapping.target)
        parent = _snapshot(parent_data, mapping.target)
        child = _child_intent(mapping, child_data)

        if child["is_set"] or child["clear"]:
            if child["is_set"]:
                if base["present"]:
                    child["changed"] = not _same_value(base["value"], child["value"])
                else:
                    child["changed"] = True
            parent_changed = not _same_snapshot(base, parent)
        else:
            parent_changed = not _same_snapshot(base, parent)

        record = {
            "target": mapping.target,
            "source": mapping.source,
            "base": base,
            "parent": parent,
            "child": child,
            "parent_changed": parent_changed,
            "action": "skip",
        }

        if not child["is_set"] and not child["clear"]:
            record["reason"] = "not-submitted"
        elif not child["changed"]:
            # Returning the value the child originally saw is not an edit.
            record["reason"] = "unchanged-by-child"
        elif not parent_changed:
            record.update(_action_for_child(child))
        elif child["clear"] and not parent["present"]:
            record.update({"action": "clear", "value": None, "reason": "both-cleared"})
        elif child["is_set"] and parent["present"] and _same_value(parent["value"], child["value"]):
            record.update(_action_for_value(True, child["value"]))
        else:
            policy = _policy_choice(mapping.on_conflict or default_conflict_policy, record)
            if policy == "parent":
                record["action"] = "keep-parent"
                record["reason"] = "parent-wins"
            elif policy == "child":
                record.update(_action_for_child(child))
                record["reason"] = "child-wins"
            elif policy == "base":
                record.update(_action_for_value(base["present"], base["value"]))
                record["reason"] = "base-wins"
            elif policy == "clear":
                record.update({"action": "clear", "value": None, "reason": "clear-wins"})
            elif policy == "error":
                raise ValueError(
                    f"Conflicting output for '{mapping.target}': "
                    f"base={base['value']!r}, parent={parent['value']!r}, child={child['value']!r}"
                )
            else:
                record["action"] = "conflict"
                record["reason"] = "parent-and-child-changed"
                conflicts[mapping.target] = deepcopy(record)

        records.append(record)
        if record["action"] in ("set", "clear", "keep-parent"):
            pending[mapping.target] = deepcopy(record)

    return records, pending, conflicts


def apply_pending_outputs(parent_data, pending):
    """Apply evaluated output records to parent task data."""

    removals = []
    for target, record in pending.items():
        if record["action"] == "set":
            parent_data[target] = deepcopy(record["value"])
        elif record["action"] == "clear":
            parent_data.pop(target, None)
            removals.append(target)
    return removals


def serialise_mapping(mapping):
    return _storage_safe(mapping.to_dict())


def deserialise_mappings(mappings):
    return [DataOutputMapping.from_dict(item) for item in mappings or []]


def serialise_audit(value):
    return _storage_safe(value)
