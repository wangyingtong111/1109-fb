from __future__ import annotations

import re
import typing
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping, MutableMapping

import marshmallow as ma


_GROUP_TOKEN_RE = re.compile(r"[^.\[\]]+")


class GroupedGroup(Mapping):
    """The resolved values for one group in a grouped multi-value field."""

    def __init__(
        self,
        group_id: str,
        values: Mapping[str, typing.Any],
        *,
        raw_values: Mapping[str, list[typing.Any]] | None = None,
        extras: Mapping[str, typing.Any] | None = None,
        raw_extras: Mapping[str, list[typing.Any]] | None = None,
    ) -> None:
        self.group_id = str(group_id)
        self.values = OrderedDict(values)
        self.raw_values = OrderedDict(raw_values or {})
        self.extras = OrderedDict(extras or {})
        self.raw_extras = OrderedDict(raw_extras or {})

    @property
    def id(self) -> str:
        """The identifier used for this group in the original input."""
        return self.group_id

    def as_dict(self, *, include_id: bool = False) -> dict[str, typing.Any]:
        result = dict(self.values)
        if self.extras:
            result["extras"] = dict(self.extras)
        if include_id:
            result["id"] = self.group_id
        return result

    def as_list(self) -> list[typing.Any]:
        return list(self.values.values())

    def __getitem__(self, key: str | int | slice) -> typing.Any:
        if isinstance(key, (int, slice)):
            return self.as_list()[key]
        return self.values[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self.values)

    def __len__(self) -> int:
        return len(self.values)

    def __repr__(self) -> str:
        return (
            f"GroupedGroup(group_id={self.group_id!r}, values={self.values!r}, "
            f"extras={self.extras!r})"
        )

    def __eq__(self, other: object) -> bool:
        if isinstance(other, GroupedGroup):
            return (
                self.group_id == other.group_id
                and self.as_dict(include_id=True) == other.as_dict(include_id=True)
            )
        if isinstance(other, Mapping):
            return dict(self) == dict(other)
        if isinstance(other, (list, tuple)):
            return self.as_list() == list(other)
        return NotImplemented

    __hash__ = None


class GroupedResult(Mapping):
    """The grouped view of a multi-value input.

    The mapping form contains ``groups`` (valid groups, in input order) and
    ``missing`` (``"<group>.<field>"`` entries). ``conflicts``, ``extras``, and
    ``invalid`` are included when present.
    """

    def __init__(
        self,
        groups: Iterable[GroupedGroup],
        missing: Iterable[str],
        *,
        conflicts: Iterable[Mapping[str, typing.Any]] = (),
        extras: Mapping[str, Mapping[str, typing.Any]] | None = None,
        invalid: Iterable[Mapping[str, typing.Any]] = (),
        partial_groups: Iterable[GroupedGroup] = (),
        field: str | None = None,
    ) -> None:
        self.groups = list(groups)
        self.missing = list(missing)
        self.conflicts = [dict(item) for item in conflicts]
        self.extras = OrderedDict(extras or {})
        self.invalid = [dict(item) for item in invalid]
        self.partial_groups = list(partial_groups)
        self.field = field

    @property
    def group_ids(self) -> list[str]:
        return [group.id for group in self.groups]

    def as_pairs(self) -> list[list[typing.Any]]:
        return [group.as_list() for group in self.groups]

    def to_dict(
        self, *, include_ids: bool = False, include_empty: bool = False
    ) -> dict[str, typing.Any]:
        result: dict[str, typing.Any] = {
            "groups": [
                group.as_dict(include_id=include_ids) if include_ids else group.as_list()
                for group in self.groups
            ],
            "missing": list(self.missing),
        }
        if self.conflicts:
            result["conflicts"] = [dict(item) for item in self.conflicts]
        if self.extras or include_empty:
            result["extras"] = {
                group_id: dict(values) for group_id, values in self.extras.items()
            }
        if self.invalid:
            result["invalid"] = [dict(item) for item in self.invalid]
        if include_ids:
            result["group_ids"] = self.group_ids
        if self.field is not None:
            result["field"] = self.field
        return result

    def __getitem__(self, key: str) -> typing.Any:
        if key == "groups":
            return self.groups
        if key == "missing":
            return self.missing
        if key == "conflicts":
            return self.conflicts
        if key == "extras":
            return self.extras
        if key == "invalid":
            return self.invalid
        if key == "group_ids":
            return self.group_ids
        if key == "field":
            return self.field
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        yield "groups"
        yield "missing"
        if self.conflicts:
            yield "conflicts"
        if self.extras:
            yield "extras"
        if self.invalid:
            yield "invalid"

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __repr__(self) -> str:
        return (
            f"GroupedResult(groups={self.groups!r}, missing={self.missing!r}, "
            f"conflicts={self.conflicts!r}, invalid={self.invalid!r})"
        )

    def __eq__(self, other: object) -> bool:
        if isinstance(other, GroupedResult):
            return self.to_dict(include_ids=True, include_empty=True) == other.to_dict(
                include_ids=True, include_empty=True
            )
        if isinstance(other, Mapping):
            other_dict = dict(other)
            other_groups = other_dict.get("groups")
            if isinstance(other_groups, list) and all(
                isinstance(group, Mapping) for group in other_groups
            ):
                comparable = self.to_dict()
                comparable["groups"] = [
                    group.as_dict() for group in self.groups
                ]
                return comparable == other_dict
            return self.to_dict() == other_dict
        if isinstance(other, (list, tuple)):
            return self.as_pairs() == list(other)
        return NotImplemented

    __hash__ = None


class _GroupSpec:
    """Normalized grouping declaration for one schema field."""

    def __init__(
        self,
        key: str,
        field: ma.fields.Field,
        declaration: typing.Any,
        defaults: Mapping[str, typing.Any],
    ) -> None:
        if declaration is True or declaration is None:
            declaration = {}
        elif isinstance(declaration, str):
            declaration = {"group_key": declaration}
        elif not isinstance(declaration, Mapping):
            declaration = {
                name: value
                for name, value in vars(declaration).items()
                if not name.startswith("_")
            }

        self.key = key
        self.field = field
        self.group_key = declaration.get("group_key", defaults["group_key"])
        self.group_type = declaration.get("group_type", defaults["group_type"])
        self.allow_extra = declaration.get("allow_extra", defaults["allow_extra"])
        self.allow_multiple = declaration.get(
            "allow_multiple", defaults["allow_multiple"]
        )
        self.require_all = declaration.get("require_all", defaults["require_all"])
        self.required_fields = tuple(
            declaration.get("required_fields", defaults["required_fields"])
        )


class _GroupBuilder:
    """Mutable group accumulator used while scanning raw input items."""

    def __init__(self, group_id: str, index: int) -> None:
        self.group_id = group_id
        self.index = index
        self.raw_values: OrderedDict[str, list[typing.Any]] = OrderedDict()
        self.raw_extras: OrderedDict[str, list[typing.Any]] = OrderedDict()
        self.invalid_fields: set[str] = set()

    def add(self, key: str, value: typing.Any) -> None:
        self.raw_values.setdefault(key, []).append(value)

    def add_extra(self, key: str, value: typing.Any) -> None:
        self.raw_extras.setdefault(key, []).append(value)


class MultiDictProxy(MutableMapping):
    """
    A proxy object which wraps multidict types along with a matching schema
    Whenever a value is looked up, it is checked against the schema to see if
    there is a matching field where `is_multiple` is True. If there is, then
    the data should be loaded as a list or tuple.

    In all other cases, __getitem__ proxies directly to the input multidict.
    """

    def __init__(
        self,
        multidict: MutableMapping,
        schema: ma.Schema,
        known_multi_fields: tuple[type, ...] = (
            ma.fields.List,
            ma.fields.Tuple,
        ),
        *,
        grouped_fields: Mapping[str, typing.Any] | Iterable[str] | None = None,
        group_key: str | None = "groups",
        group_delimiter: str = ".",
        group_type: type | typing.Callable[[str], typing.Any] | None = None,
        allow_extra: typing.Any = (),
        allow_multiple: typing.Any = False,
        require_all: bool = True,
        strict: bool = False,
    ):
        self.data = multidict
        self.known_multi_fields = known_multi_fields
        self.multiple_keys = self._collect_multiple_keys(schema)
        self.group_key = group_key
        self.group_delimiter = group_delimiter
        self.group_type = group_type
        self.allow_extra = allow_extra
        self.allow_multiple = allow_multiple
        self.require_all = require_all
        self.strict = strict
        self.schema = schema
        self._schema_field_keys = self._collect_schema_field_keys(schema)
        self.group_specs = self._collect_group_specs(schema, grouped_fields)
        self._scan_cache: tuple[
            OrderedDict[str, _GroupBuilder],
            OrderedDict[str, str],
            list[dict[str, typing.Any]],
        ] | None = None

    def _is_multiple(self, field: ma.fields.Field) -> bool:
        """Return whether or not `field` handles repeated/multi-value arguments."""
        # fields which set `is_multiple = True/False` will have the value selected,
        # otherwise, we check for explicit criteria
        is_multiple_attr = getattr(field, "is_multiple", None)
        if is_multiple_attr is not None:
            return is_multiple_attr
        return isinstance(field, self.known_multi_fields)

    def _collect_multiple_keys(self, schema: ma.Schema) -> set[str]:
        result = set()
        for name, field in schema.fields.items():
            if not self._is_multiple(field):
                continue
            result.add(field.data_key if field.data_key is not None else name)
        return result

    def _collect_schema_field_keys(self, schema: ma.Schema) -> dict[str, ma.fields.Field]:
        result = {}
        for name, field in schema.fields.items():
            result[name] = field
            if field.data_key is not None:
                result[field.data_key] = field
        return result

    def _collect_group_specs(
        self,
        schema: ma.Schema,
        grouped_fields: Mapping[str, typing.Any] | Iterable[str] | None,
    ) -> dict[str, _GroupSpec]:
        defaults = {
            "group_key": self.group_key,
            "group_type": self.group_type,
            "allow_extra": self.allow_extra,
            "allow_multiple": self.allow_multiple,
            "require_all": self.require_all,
            "required_fields": (),
        }
        if isinstance(grouped_fields, Mapping):
            requested = dict(grouped_fields)
        elif grouped_fields:
            requested = {name: {} for name in grouped_fields}
        else:
            requested = {}

        result: dict[str, _GroupSpec] = {}
        for name, field in schema.fields.items():
            field_key = field.data_key if field.data_key is not None else name
            declaration = self._group_declaration(field)
            if name in requested:
                declaration = requested[name]
            elif field_key in requested:
                declaration = requested[field_key]
            if declaration is None:
                continue
            result[field_key] = _GroupSpec(field_key, field, declaration, defaults)
        return result

    @staticmethod
    def _group_declaration(field: ma.fields.Field) -> typing.Any:
        for attr in ("grouped", "is_grouped"):
            value = getattr(field, attr, None)
            if value:
                return value
        metadata = getattr(field, "metadata", None) or {}
        for key in ("grouped", "is_grouped", "group"):
            value = metadata.get(key)
            if value:
                return value
        if metadata.get("group_key") or metadata.get("group_type"):
            return metadata
        return None

    def _iter_raw_items(self) -> Iterator[tuple[typing.Any, typing.Any]]:
        """Yield all key/value pairs from the wrapped multidict in input order."""
        data = self.data
        items = getattr(data, "items", None)
        if callable(items):
            try:
                pairs = items(multi=True)
            except TypeError:
                allitems = getattr(data, "allitems", None)
                if callable(allitems):
                    for key, value in allitems():
                        yield from self._expand_raw_value(key, value)
                    return
                lists = getattr(data, "lists", None)
                if callable(lists):
                    for key, values in lists():
                        for value in values:
                            yield key, value
                    return
                pairs = items()
            for key, value in pairs:
                yield from self._expand_raw_value(key, value)
            return
        allitems = getattr(data, "allitems", None)
        if callable(allitems):
            for key, value in allitems():
                yield from self._expand_raw_value(key, value)
            return
        lists = getattr(data, "lists", None)
        if callable(lists):
            for key, values in lists():
                for value in values:
                    yield key, value
            return
        for key in data:
            getlist = getattr(data, "getlist", None)
            if callable(getlist):
                values = getlist(key)
            else:
                values = data[key]
            if isinstance(values, (list, tuple)):
                for value in values:
                    yield key, value
            else:
                yield key, values

    @staticmethod
    def _expand_raw_value(
        key: typing.Any, value: typing.Any
    ) -> Iterator[tuple[typing.Any, typing.Any]]:
        if isinstance(value, (list, tuple)):
            for item in value:
                yield key, item
        else:
            yield key, value

    def _parse_group_key(
        self, key: typing.Any
    ) -> tuple[str, str | None] | None:
        if not isinstance(key, str) or key in self._schema_field_keys:
            return None

        prefixes = {
            spec.group_key for spec in self.group_specs.values() if spec.group_key
        }
        if self.group_key:
            prefixes.add(self.group_key)

        bracketed = "[" in key
        if not bracketed:
            for prefix in prefixes:
                marker = f"{prefix}{self.group_delimiter}"
                if key.startswith(marker):
                    tokens = key.split(self.group_delimiter)
                    if len(tokens) >= 3:
                        return tokens[1], tokens[2]
                    if len(tokens) == 2:
                        return tokens[1], None
            if self.group_delimiter and self.group_delimiter in key:
                tokens = key.split(self.group_delimiter)
                if len(tokens) >= 3 and tokens[-1] in self._schema_field_keys:
                    return tokens[1], tokens[-1]
                if len(tokens) == 2 and tokens[0] in self._schema_field_keys:
                    return tokens[1], tokens[0]
            return None

        tokens = _GROUP_TOKEN_RE.findall(key)
        if not tokens:
            return None
        if tokens[0] in prefixes:
            if len(tokens) < 2:
                return None
            if len(tokens) == 2:
                return tokens[1], None
            return tokens[1], tokens[2]
        if len(tokens) == 2:
            if tokens[0] in self._schema_field_keys:
                return tokens[1], tokens[0]
            return tokens[0], tokens[1]
        if tokens[0] in self._schema_field_keys:
            return tokens[1], tokens[0]
        return tokens[1], tokens[-1]

    def _normalize_group_id(
        self,
        raw_group_id: str,
        spec: _GroupSpec | None,
    ) -> tuple[str | None, typing.Any]:
        if raw_group_id == "":
            return None, None
        group_type = spec.group_type if spec is not None else self.group_type
        if group_type is None:
            return raw_group_id, raw_group_id
        try:
            return raw_group_id, group_type(raw_group_id)
        except (TypeError, ValueError):
            return None, None

    def _is_extra_allowed(
        self,
        group_id: str,
        field: str,
        value: typing.Any,
        spec: _GroupSpec | None,
    ) -> bool:
        policies = [self.allow_extra]
        if spec is not None:
            policies.insert(0, spec.allow_extra)
        for policy in policies:
            if policy is True:
                return True
            if callable(policy):
                if policy(group_id, field, value):
                    return True
                continue
            if isinstance(policy, Mapping):
                allowed = self._group_policy_value(policy, group_id)
                if allowed is True:
                    return True
                if allowed and field in allowed:
                    return True
                continue
            if isinstance(policy, str):
                if field == policy:
                    return True
                continue
            if isinstance(policy, Iterable) and field in policy:
                return True
        return False

    @staticmethod
    def _group_policy_value(
        policy: Mapping[typing.Any, typing.Any], group_id: str
    ) -> typing.Any:
        for key in (group_id, "*"):
            if key in policy:
                return policy[key]
        try:
            number = int(group_id)
        except (TypeError, ValueError):
            return None
        return policy.get(number)

    def _is_multiple_allowed(
        self,
        group_id: str,
        field: str,
        values: list[typing.Any],
        spec: _GroupSpec | None,
    ) -> bool:
        policies = [self.allow_multiple]
        if spec is not None:
            policies.insert(0, spec.allow_multiple)
        for policy in policies:
            if policy is True:
                return True
            if callable(policy):
                if policy(group_id, field, values):
                    return True
                continue
            if isinstance(policy, Mapping):
                allowed = self._group_policy_value(policy, group_id)
                if allowed is True:
                    return True
                if allowed and field in allowed:
                    return True
                continue
            if isinstance(policy, str):
                if field == policy:
                    return True
                continue
            if isinstance(policy, Iterable) and field in policy:
                return True
        return False

    def _scan_grouped(self) -> tuple[
        OrderedDict[str, _GroupBuilder],
        OrderedDict[str, str],
        list[dict[str, typing.Any]],
    ]:
        if self._scan_cache is not None:
            return self._scan_cache

        builders: OrderedDict[str, _GroupBuilder] = OrderedDict()
        auto_fields: OrderedDict[str, str] = OrderedDict()
        invalid: list[dict[str, typing.Any]] = []

        for index, (key, value) in enumerate(self._iter_raw_items()):
            parsed = self._parse_group_key(key)
            if parsed is None:
                continue
            raw_group_id, raw_field = parsed
            spec = self.group_specs.get(raw_field) if raw_field is not None else None
            if raw_field is not None and spec is None:
                schema_field = self._schema_field_keys.get(raw_field)
                if schema_field is not None:
                    candidate_key = (
                        schema_field.data_key
                        if schema_field.data_key is not None
                        else raw_field
                    )
                    spec = self.group_specs.get(candidate_key)
            group_id, _ = self._normalize_group_id(raw_group_id, spec)
            if group_id is None:
                invalid.append(
                    {
                        "group": raw_group_id,
                        "field": raw_field,
                        "value": value,
                        "reason": "invalid_group",
                    }
                )
                continue

            builder = builders.get(group_id)
            if builder is None:
                builder = _GroupBuilder(group_id, index)
                builders[group_id] = builder
            if raw_field is None:
                continue

            if spec is not None:
                builder.add(spec.key, value)
                continue

            schema_field = self._schema_field_keys.get(raw_field)
            if schema_field is None:
                if self._is_extra_allowed(group_id, raw_field, value, spec):
                    builder.add_extra(raw_field, value)
                else:
                    builder.invalid_fields.add(raw_field)
                    invalid.append(
                        {
                            "group": group_id,
                            "field": raw_field,
                            "value": value,
                            "reason": "unknown_field",
                        }
                    )
                continue

            field_key = (
                schema_field.data_key
                if schema_field.data_key is not None
                else raw_field
            )
            if self.group_specs:
                if self._is_extra_allowed(group_id, field_key, value, spec):
                    builder.add_extra(field_key, value)
                else:
                    builder.invalid_fields.add(field_key)
                    invalid.append(
                        {
                            "group": group_id,
                            "field": field_key,
                            "value": value,
                            "reason": "unexpected_field",
                        }
                    )
                continue

            builder.add(field_key, value)
            if field_key not in auto_fields:
                auto_fields[field_key] = field_key

        self._scan_cache = (builders, auto_fields, invalid)
        return self._scan_cache

    @staticmethod
    def _display_value(values: list[typing.Any]) -> typing.Any:
        if len(values) == 1:
            return values[0]
        return list(values)

    def _convert_group_value(
        self,
        field: ma.fields.Field,
        field_key: str,
        values: list[typing.Any],
        *,
        as_lists: bool,
        convert: bool,
    ) -> typing.Any:
        if not convert:
            value = self._display_value(values)
        elif isinstance(field, ma.fields.List):
            inner = getattr(field, "inner", None)
            if len(values) == 1 and inner is not None:
                value = inner._deserialize(values[0], field_key, {})
            else:
                value = field._deserialize(list(values), field_key, {})
        elif isinstance(field, ma.fields.Tuple) and len(values) > 1:
            value = field._deserialize(list(values), field_key, {})
        else:
            raw = values[0] if len(values) == 1 else list(values)
            value = field._deserialize(raw, field_key, {})
        if as_lists and not isinstance(value, (list, tuple)):
            return [value]
        return value

    def _group_result(
        self,
        field: str | None = None,
        *,
        as_lists: bool = False,
        convert: bool = True,
    ) -> GroupedResult:
        builders, auto_fields, invalid = self._scan_grouped()
        if field is not None and field not in self.group_specs:
            if field not in self._schema_field_keys:
                raise KeyError(field)
            schema_field = self._schema_field_keys[field]
            field_key = (
                schema_field.data_key if schema_field.data_key is not None else field
            )
        else:
            field_key = field

        if field_key is not None:
            expected = [field_key]
            specs = {field_key: self.group_specs.get(field_key)}
        elif self.group_specs:
            expected = list(self.group_specs)
            specs = dict(self.group_specs)
        else:
            expected = list(auto_fields)
            specs = {key: None for key in expected}

        groups: list[GroupedGroup] = []
        partial_groups: list[GroupedGroup] = []
        missing: list[str] = []
        conflicts: list[dict[str, typing.Any]] = []
        extras: OrderedDict[str, Mapping[str, typing.Any]] = OrderedDict()

        for builder in builders.values():
            present = OrderedDict()
            raw_values = OrderedDict()
            group_conflicts = []

            required = {
                key
                for key in expected
                if (
                    (specs.get(key) is not None and specs[key].require_all)
                    or (
                        specs.get(key) is None and self.require_all
                    )
                    or self._schema_field_keys[key].required
                    or (
                        specs.get(key) is not None
                        and key in specs[key].required_fields
                    )
                )
            }

            ordered_keys = [
                key for key in builder.raw_values if key in expected
            ]
            ordered_keys.extend(key for key in expected if key not in builder.raw_values)
            for key in ordered_keys:
                values = builder.raw_values.get(key)
                if not values:
                    if key in required:
                        missing.append(f"{builder.group_id}.{key}")
                    continue
                spec = specs.get(key)
                field_obj = spec.field if spec is not None else self._schema_field_keys[key]
                if len(values) > 1 and not self._is_multiple_allowed(
                    builder.group_id, key, values, spec
                ):
                    group_conflicts.append(
                        {
                            "group": builder.group_id,
                            "field": key,
                            "values": list(values),
                            "reason": "ambiguous",
                        }
                    )
                    conflicts.append(group_conflicts[-1])
                    continue
                raw_values[key] = list(values)
                try:
                    present[key] = self._convert_group_value(
                        field_obj,
                        key,
                        values,
                        as_lists=as_lists,
                        convert=convert,
                    )
                except ma.ValidationError as error:
                    builder.invalid_fields.add(key)
                    invalid.append(
                        {
                            "group": builder.group_id,
                            "field": key,
                            "value": values[0] if len(values) == 1 else list(values),
                            "reason": "invalid_value",
                            "messages": error.messages,
                        }
                    )

            group_extras = OrderedDict()
            group_raw_extras = OrderedDict()
            for key, values in builder.raw_extras.items():
                group_raw_extras[key] = list(values)
                group_extras[key] = (
                    list(values)
                    if as_lists
                    else self._display_value(values)
                )
            if group_extras:
                extras[builder.group_id] = group_extras

            if not present and not group_extras and not group_conflicts:
                continue
            group = GroupedGroup(
                builder.group_id,
                present,
                raw_values=raw_values,
                extras=group_extras,
                raw_extras=group_raw_extras,
            )
            invalid_here = bool(builder.invalid_fields)
            complete = required.issubset(present) and not group_conflicts and not invalid_here
            if complete and (present or group_extras):
                groups.append(group)
            else:
                partial_groups.append(group)

        result = GroupedResult(
            groups,
            missing,
            conflicts=conflicts,
            extras=extras,
            invalid=invalid,
            partial_groups=partial_groups,
            field=field_key,
        )
        if self.strict and (missing or conflicts or invalid):
            raise ma.ValidationError(result.to_dict(include_ids=True))
        return result

    def load_grouped(
        self,
        field: str | None = None,
        *,
        as_lists: bool = False,
        convert: bool = True,
    ) -> GroupedResult:
        """Load an explicitly grouped multi-value field.

        ``field`` may be a schema field name or its ``data_key``. When omitted,
        all fields declared as grouped are resolved into one group result.
        """
        return self._group_result(field, as_lists=as_lists, convert=convert)

    def grouped_values(
        self,
        field: str | None = None,
        *,
        as_lists: bool = False,
        convert: bool = True,
    ) -> GroupedResult:
        """Alias for :meth:`load_grouped`."""
        return self.load_grouped(field, as_lists=as_lists, convert=convert)

    @property
    def grouped(self) -> dict[str, GroupedResult]:
        """Return one grouped result for each explicitly declared field."""
        return {field: self.load_grouped(field) for field in self.group_specs}

    @property
    def groups(self) -> GroupedResult:
        """Return the combined grouped result for all declared fields."""
        return self.load_grouped()

    @property
    def grouped_result(self) -> GroupedResult:
        """Alias for :attr:`groups`."""
        return self.groups

    def __getitem__(self, key: str) -> typing.Any:
        val = self.data.get(key, ma.missing)
        if val is ma.missing or key not in self.multiple_keys:
            return val
        if hasattr(self.data, "getlist"):
            return self.data.getlist(key)
        if hasattr(self.data, "getall"):
            return self.data.getall(key)
        if isinstance(val, (list, tuple)):
            return val
        if val is None:
            return None
        return [val]

    def __str__(self) -> str:  # str(proxy) proxies to str(proxy.data)
        return str(self.data)

    def __repr__(self) -> str:
        return (
            f"MultiDictProxy(data={self.data!r}, multiple_keys={self.multiple_keys!r})"
        )

    def __delitem__(self, key: str) -> None:
        del self.data[key]

    def __setitem__(self, key: str, value: typing.Any) -> None:
        self.data[key] = value

    def __getattr__(self, name: str) -> typing.Any:
        return getattr(self.data, name)

    def __iter__(self) -> typing.Iterator[str]:
        for x in iter(self.data):
            # special case for header dicts which produce an iterator of tuples
            # instead of an iterator of strings
            if isinstance(x, tuple):
                yield x[0]
            else:
                yield x

    def __contains__(self, x: object) -> bool:
        return x in self.data

    def __len__(self) -> int:
        return len(self.data)

    def __eq__(self, other: object) -> bool:
        return self.data == other

    def __ne__(self, other: object) -> bool:
        return self.data != other
