"""Selection of display units for groups of business values.

This module implements a local, side-effect free unit selection pass.  It is
independent from ``Quantity.to`` and from the registry-wide preferred units:
the registry is only used to parse units and to convert quantities.
"""

from __future__ import annotations

import numbers
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from math import floor, log10
from typing import TYPE_CHECKING, Any

from ...errors import (
    DimensionalityError,
    NoCommonUnitError,
    OffsetUnitCalculusError,
    PintError,
)

if TYPE_CHECKING:
    from ..._typing import UnitLike
    from .quantity import PlainQuantity
    from .registry import GenericPlainRegistry
    from .unit import PlainUnit


@dataclass(frozen=True)
class UnitPrecision:
    """How a converted value is represented in the target unit.

    Exactly one of ``decimals``, ``quantum`` and ``significant_digits`` may be
    supplied.  A bare integer passed as precision is interpreted as a number of
    decimal places; a :class:`~decimal.Decimal` or a quantity is interpreted as
    a rounding quantum.
    """

    decimals: int | None = None
    quantum: Decimal | str | PlainQuantity | None = None
    significant_digits: int | None = None

    def __post_init__(self) -> None:
        supplied = sum(
            value is not None
            for value in (self.decimals, self.quantum, self.significant_digits)
        )
        if supplied != 1:
            raise ValueError(
                "UnitPrecision requires exactly one of decimals, quantum, "
                "or significant_digits"
            )

        if self.decimals is not None and self.decimals < 0:
            raise ValueError("decimals must be non-negative")

        if self.significant_digits is not None and self.significant_digits < 1:
            raise ValueError("significant_digits must be at least one")


@dataclass(frozen=True)
class UnitField:
    """A quantity together with the units its receiver accepts."""

    quantity: PlainQuantity
    allowed_units: tuple[UnitLike, ...]
    precision: int | Decimal | str | PlainQuantity | UnitPrecision | None = None
    name: Hashable | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "allowed_units", _unit_like_sequence(self.allowed_units)
        )


@dataclass(frozen=True)
class SelectionConflict:
    """A constraint that prevents a shared representation."""

    kind: str
    key: Hashable
    unit: PlainUnit | None
    detail: str


@dataclass(frozen=True)
class SelectedValue:
    """One row in a :class:`UnitSelection`."""

    key: Hashable
    original: PlainQuantity
    quantity: PlainQuantity
    displayed: PlainQuantity
    precision: Any
    exact: bool
    group: str

    @property
    def magnitude(self) -> Any:
        """Magnitude of the current, unrounded conversion."""

        return self.quantity.magnitude

    @property
    def units(self) -> PlainUnit:
        """Units of the current conversion."""

        return self.quantity.units

    @property
    def selected_unit(self) -> PlainUnit:
        """Alias for :attr:`units`."""

        return self.quantity.units

    @property
    def formatted(self) -> str:
        """The selected value rendered with this row's own precision."""

        return _render_quantity(self.displayed, self.precision)

    def report(self, original_format: str = "~") -> str:
        """Return both the original and current representation for verification."""

        return (
            f"{self.key}: {format(self.original, original_format)} -> "
            f"{self.formatted}"
        )

    def __str__(self) -> str:
        return self.formatted


@dataclass(frozen=True)
class UnitSelection:
    """Result of a local group-level unit selection.

    The exact conversion is always available through :attr:`quantities` and the
    original quantities through :attr:`original_quantities`.  When a precision
    was declared, :attr:`displayed_quantities` contains the correspondingly
    rounded values.
    """

    rows: tuple[SelectedValue, ...]
    group_units: dict[str, PlainUnit]

    @property
    def quantities(self) -> tuple[PlainQuantity, ...]:
        return tuple(row.quantity for row in self.rows)

    @property
    def values(self) -> tuple[PlainQuantity, ...]:
        """Alias for :attr:`quantities`."""

        return self.quantities

    @property
    def displayed_quantities(self) -> tuple[PlainQuantity, ...]:
        return tuple(row.displayed for row in self.rows)

    @property
    def original_quantities(self) -> tuple[PlainQuantity, ...]:
        return tuple(row.original for row in self.rows)

    @property
    def originals(self) -> tuple[PlainQuantity, ...]:
        """Alias for :attr:`original_quantities`."""

        return self.original_quantities

    @property
    def units(self) -> tuple[PlainUnit, ...]:
        return tuple(row.units for row in self.rows)

    @property
    def selected_units(self) -> tuple[PlainUnit, ...]:
        """Alias for :attr:`units`."""

        return self.units

    @property
    def unit(self) -> PlainUnit | None:
        """The single common unit, or ``None`` when rows use several units."""

        if not self.rows:
            return None
        first = self.rows[0].units
        if all(row.units == first for row in self.rows):
            return first
        return None

    @property
    def units_by_key(self) -> dict[Hashable, PlainUnit]:
        return {row.key: row.units for row in self.rows}

    @property
    def exact(self) -> bool:
        """Whether every displayed value can be checked against its original."""

        return all(row.exact for row in self.rows)

    def __len__(self) -> int:
        return len(self.rows)

    def __iter__(self):
        return iter(self.rows)

    def __getitem__(self, item: int | slice):
        return self.rows[item]

    def report(self, original_format: str = "~") -> list[str]:
        """Return one verifiable original/current line per row."""

        return [row.report(original_format) for row in self.rows]


@dataclass(frozen=True)
class _Field:
    key: Hashable
    label: str
    quantity: PlainQuantity
    allowed_units: tuple[UnitLike, ...]
    precision: Any


def _unit_like_sequence(value: Any) -> tuple[Any, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, Mapping) or isinstance(value, numbers.Number):
        raise TypeError("allowed_units must be a unit or an iterable of units")
    if hasattr(value, "magnitude") and hasattr(value, "units"):
        return (value,)
    if isinstance(value, (set, frozenset)):
        return tuple(sorted(value, key=str))
    try:
        return tuple(value)
    except TypeError as exc:
        raise TypeError(
            "allowed_units must be a unit or an iterable of units"
        ) from exc


def _is_quantity(value: Any) -> bool:
    return hasattr(value, "magnitude") and hasattr(value, "units")


def _as_unit(registry: GenericPlainRegistry, value: Any) -> PlainUnit:
    if _is_quantity(value):
        value = value.units
    return registry.Unit(value)


def _unit_key(unit: PlainUnit) -> Any:
    return unit._units


def _format_units(units: Iterable[PlainUnit]) -> str:
    return ", ".join(str(unit) for unit in units)


def _allowed_for(
    key: Hashable,
    index: int,
    allowed_units: Any,
    count: int,
) -> tuple[UnitLike, ...]:
    if allowed_units is None:
        raise ValueError(f"No allowed units were supplied for {key!r}")

    if isinstance(allowed_units, Mapping):
        try:
            return _unit_like_sequence(allowed_units[key])
        except KeyError as exc:
            raise ValueError(f"No allowed units were supplied for {key!r}") from exc

    if isinstance(allowed_units, str) or hasattr(allowed_units, "units"):
        return _unit_like_sequence(allowed_units)

    values = _unit_like_sequence(allowed_units)
    if len(values) != count:
        raise ValueError(
            "allowed_units must contain one entry per value when it is a sequence"
        )
    return _unit_like_sequence(values[index])


def _precision_for(
    key: Hashable,
    index: int,
    precision: Any,
    count: int,
) -> Any:
    if precision is None:
        return None

    if isinstance(precision, Mapping):
        return precision.get(key)

    if isinstance(
        precision,
        (UnitPrecision, int, Decimal, str, numbers.Number),
    ) or _is_quantity(precision):
        return precision

    try:
        values = tuple(precision)
    except TypeError as exc:
        raise TypeError("precision must be a scalar, mapping, or sequence") from exc

    if len(values) != count:
        raise ValueError(
            "precision must contain one entry per value when it is a sequence"
        )
    return values[index]


def _normalize_fields(
    registry: GenericPlainRegistry,
    values: Any,
    allowed_units: Any,
    precision: Any,
) -> list[_Field]:
    if isinstance(values, Mapping):
        items = list(values.items())
        count = len(items)
        fields: list[_Field] = []

        for index, (key, raw) in enumerate(items):
            label = str(key)
            if isinstance(raw, UnitField):
                quantity = raw.quantity
                allowed = raw.allowed_units
                declared_precision = raw.precision
            elif (
                isinstance(raw, Sequence)
                and not isinstance(raw, (str, bytes))
                and len(raw) in (2, 3)
                and _is_quantity(raw[0])
            ):
                quantity = raw[0]
                allowed = raw[1]
                declared_precision = raw[2] if len(raw) == 3 else None
            else:
                quantity = raw
                allowed = _allowed_for(key, index, allowed_units, count)
                declared_precision = None

            fields.append(
                _Field(
                    key,
                    label,
                    quantity,
                    _unit_like_sequence(allowed),
                    declared_precision
                    if declared_precision is not None
                    else _precision_for(key, index, precision, count),
                )
            )

        return fields

    try:
        sequence = list(values)
    except TypeError as exc:
        raise TypeError("values must be a mapping or a sequence of quantities") from exc

    count = len(sequence)
    fields = []
    for index, raw in enumerate(sequence):
        key = index
        if isinstance(raw, UnitField):
            quantity = raw.quantity
            allowed = raw.allowed_units
            declared_precision = raw.precision
            if raw.name is not None:
                key = raw.name
            label = str(key)
        elif (
            isinstance(raw, Sequence)
            and not isinstance(raw, (str, bytes))
            and len(raw) in (2, 3)
            and _is_quantity(raw[0])
        ):
            quantity = raw[0]
            allowed = raw[1]
            declared_precision = raw[2] if len(raw) == 3 else None
            label = str(key)
        else:
            quantity = raw
            allowed = _allowed_for(key, index, allowed_units, count)
            declared_precision = None
            label = str(key)

        fields.append(
            _Field(
                key,
                label,
                quantity,
                _unit_like_sequence(allowed),
                declared_precision
                if declared_precision is not None
                else _precision_for(key, index, precision, count),
            )
        )

    return fields


def _normalize_groups(
    groups: Any,
    fields: Sequence[_Field],
) -> tuple[list[list[_Field]], dict[Any, str], dict[Any, list[str]]]:
    if not fields:
        return [], {}, {}

    key_to_index = {field.key: index for index, field in enumerate(fields)}
    if len(key_to_index) != len(fields):
        raise ValueError("field keys must be unique")

    names: list[str] = []
    members: list[list[Hashable]] = []

    if groups is None:
        members = [[field.key for field in fields]]
        names = ["all"]
    elif isinstance(groups, Mapping):
        for name, keys in groups.items():
            names.append(str(name))
            members.append(list(keys))
    else:
        for index, keys in enumerate(groups):
            names.append(f"group{index}")
            members.append(list(keys))

    for keys in members:
        unknown = [key for key in keys if key not in key_to_index]
        if unknown:
            raise ValueError(f"Group refers to unknown field(s): {unknown!r}")

    parent = list(range(len(fields)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    for keys in members:
        if not keys:
            continue
        first = key_to_index[keys[0]]
        for key in keys[1:]:
            union(first, key_to_index[key])

    components: dict[int, list[_Field]] = {}
    for index, field in enumerate(fields):
        components.setdefault(find(index), []).append(field)

    component_names: dict[int, list[str]] = {}
    if groups is None:
        component_names[find(0)] = ["all"]
    else:
        for name, keys in zip(names, members):
            if keys:
                component_names.setdefault(find(key_to_index[keys[0]]), []).append(name)

    labels: dict[Any, str] = {}
    aliases: dict[Any, list[str]] = {}
    ordered_components: list[list[_Field]] = []
    for root, component in components.items():
        component_names.setdefault(root, [])
        names_for_component = component_names[root]
        aliases[component[0].key] = names_for_component
        if names_for_component:
            label = ", ".join(names_for_component)
        elif len(component) == 1:
            label = str(component[0].key)
        else:
            label = ", ".join(field.label for field in component)

        for field in component:
            labels[field.key] = label
        ordered_components.append(component)

    return ordered_components, labels, aliases


def _normalize_fixed_units(
    registry: GenericPlainRegistry,
    fixed_units: Any,
    fields: Sequence[_Field],
) -> dict[Hashable, PlainUnit]:
    if fixed_units is None:
        return {}

    if not isinstance(fixed_units, Mapping):
        raise TypeError("fixed_units must be a mapping of field key to unit")

    result: dict[Hashable, PlainUnit] = {}
    known = {field.key for field in fields}
    for key, unit in fixed_units.items():
        if key not in known:
            raise ValueError(f"fixed_units refers to unknown field {key!r}")
        result[key] = _as_unit(registry, unit)
    return result


def _candidate_order(
    registry: GenericPlainRegistry,
    fields: Sequence[_Field],
    preferred_units: Any,
    fixed: dict[Hashable, PlainUnit],
) -> tuple[list[PlainUnit], list[SelectionConflict]]:
    fixed_for_group = [
        fixed[field.key] for field in fields if field.key in fixed
    ]
    if fixed_for_group:
        first = fixed_for_group[0]
        if any(_unit_key(unit) != _unit_key(first) for unit in fixed_for_group[1:]):
            return [], [
                SelectionConflict(
                    "fixed_unit",
                    field.key,
                    first,
                    f"previously selected unit {first} conflicts with another "
                    "fixed unit in this group",
                )
                for field in fields
                if field.key in fixed
            ]

        fixed_key = _unit_key(first)
        blockers: list[SelectionConflict] = []
        for field in fields:
            if field.key in fixed:
                continue
            try:
                allowed = [_as_unit(registry, value) for value in field.allowed_units]
            except Exception as exc:
                raise ValueError(
                    f"Invalid allowed unit for field {field.key!r}: {exc}"
                ) from exc
            if not any(_unit_key(unit) == fixed_key for unit in allowed):
                blockers.append(
                    SelectionConflict(
                        "fixed_unit",
                        field.key,
                        first,
                        f"field {field.label!r} allows only {_format_units(allowed)}, "
                        f"which excludes its previously selected unit {first}",
                    )
                )
        if blockers:
            return [], blockers
        return [first], []

    allowed_by_field: list[list[PlainUnit]] = []
    for field in fields:
        try:
            units = [_as_unit(registry, value) for value in field.allowed_units]
        except Exception as exc:
            raise ValueError(
                f"Invalid allowed unit for field {field.key!r}: {exc}"
            ) from exc
        if not units:
            return [], [
                SelectionConflict(
                    "allowed_units",
                    field.key,
                    None,
                    f"field {field.label!r} has an empty allowed-unit list",
                )
            ]
        allowed_by_field.append(units)

    common_keys = set.intersection(
        *({_unit_key(unit) for unit in units} for units in allowed_by_field)
    )
    if not common_keys:
        smallest = sorted(
            (
                (len(units), field, units)
                for field, units in zip(fields, allowed_by_field)
            ),
            key=lambda item: item[0],
        )
        blockers: list[SelectionConflict] = []
        for _, field, units in smallest[:2]:
            blockers.append(
                SelectionConflict(
                    "allowed_units",
                    field.key,
                    None,
                    f"field {field.label!r} allows only {_format_units(units)}",
                )
            )
        return [], blockers

    order: list[PlainUnit] = []

    if preferred_units is not None:
        if isinstance(preferred_units, Mapping):
            preferred = preferred_units.get(fields[0].key)
        else:
            preferred = preferred_units

        if isinstance(preferred, str) or hasattr(preferred, "units"):
            preferred = [preferred]

        for value in preferred or ():
            try:
                unit = _as_unit(registry, value)
            except Exception:
                # A global preference must never invalidate a local contract.
                continue
            key = _unit_key(unit)
            if key in common_keys and all(_unit_key(u) != key for u in order):
                order.append(unit)

    for units in allowed_by_field:
        for unit in units:
            key = _unit_key(unit)
            if key in common_keys and all(_unit_key(u) != key for u in order):
                order.append(unit)

    return order, []


def _decimal_from_magnitude(value: Any) -> Decimal:
    if hasattr(value, "nominal_value"):
        value = value.nominal_value
    if isinstance(value, Decimal):
        return value
    if isinstance(value, numbers.Integral):
        return Decimal(int(value))
    if isinstance(value, numbers.Rational):
        return Decimal(value.numerator) / Decimal(value.denominator)
    return Decimal(str(value))


def _quantum_for(
    registry: GenericPlainRegistry,
    field: _Field,
    target_unit: PlainUnit,
    magnitude: Decimal,
) -> Decimal | None:
    precision = field.precision
    if precision is None:
        return None

    if isinstance(precision, UnitPrecision):
        if precision.decimals is not None:
            return Decimal(1).scaleb(-precision.decimals)
        if precision.quantum is not None:
            precision = precision.quantum
        elif precision.significant_digits is not None:
            if magnitude == 0:
                return Decimal(1)
            exponent = floor(log10(abs(float(magnitude))))
            return Decimal(1).scaleb(exponent - precision.significant_digits + 1)
        else:  # pragma: no cover - guarded by UnitPrecision validation
            return None

    if isinstance(precision, int) and not isinstance(precision, bool):
        return Decimal(1).scaleb(-precision)

    if isinstance(precision, Decimal):
        return abs(precision)

    if isinstance(precision, str):
        try:
            return abs(Decimal(precision))
        except InvalidOperation as exc:
            raise ValueError(f"Invalid precision quantum {precision!r}") from exc

    if _is_quantity(precision):
        converted = precision.to(target_unit)
        return abs(_decimal_from_magnitude(converted.magnitude))

    if isinstance(precision, numbers.Number) and not isinstance(precision, bool):
        return abs(Decimal(str(precision)))

    raise TypeError(
        "precision must be an int, Decimal, quantity, UnitPrecision, or None"
    )


def _round_for_precision(
    value: Decimal,
    quantum: Decimal,
) -> Decimal:
    if quantum <= 0:
        raise ValueError("precision quantum must be positive")

    digits = len(value.as_tuple().digits)
    exponent = value.as_tuple().exponent
    with localcontext() as context:
        context.prec = max(28, digits + abs(exponent) + 10)
        return value.quantize(quantum, rounding=ROUND_HALF_UP)


def _is_representable(value: Decimal, quantum: Decimal) -> tuple[bool, Decimal]:
    rounded = _round_for_precision(value, quantum)
    # Pint converts through floating-point factors.  Treat only numerical
    # noise from that path as exact; a real rounding step remains a blocker.
    tolerance = max(
        abs(value) * Decimal("1e-12"),
        quantum * Decimal("1e-9"),
        Decimal("1e-15"),
    )
    return abs(rounded - value) <= tolerance, rounded


def _quantity_with_magnitude(
    quantity: PlainQuantity,
    magnitude: Any,
    units: PlainUnit,
) -> PlainQuantity:
    return quantity._REGISTRY.Quantity(magnitude, units)


def _magnitude_as_number(value: Decimal) -> Any:
    if value == value.to_integral_value():
        return int(value)
    return float(value)


def _quantum_decimals(quantum: Decimal) -> int:
    exponent = quantum.as_tuple().exponent
    return max(0, -exponent)


def _render_quantity(quantity: PlainQuantity, precision: Any) -> str:
    if precision is None:
        return format(quantity)

    magnitude = quantity.magnitude
    units = format(quantity.units)

    if isinstance(precision, UnitPrecision):
        if precision.decimals is not None:
            return f"{magnitude:.{precision.decimals}f} {units}"
        if precision.significant_digits is not None:
            return f"{magnitude:.{precision.significant_digits}g} {units}"
        precision = precision.quantum

    if isinstance(precision, int) and not isinstance(precision, bool):
        return f"{magnitude:.{precision}f} {units}"

    if isinstance(precision, Decimal):
        return f"{magnitude:.{_quantum_decimals(abs(precision))}f} {units}"

    if isinstance(precision, str):
        try:
            quantum = abs(Decimal(precision))
        except InvalidOperation:
            return format(quantity)
        return f"{magnitude:.{_quantum_decimals(quantum)}f} {units}"

    if _is_quantity(precision):
        quantum_quantity = precision.to(quantity.units)
        quantum = abs(_decimal_from_magnitude(quantum_quantity.magnitude))
        decimals = _quantum_decimals(quantum)
        return f"{magnitude:.{decimals}f} {units}"

    return format(quantity)


def _check_candidate(
    registry: GenericPlainRegistry,
    fields: Sequence[_Field],
    candidate: PlainUnit,
    fixed: dict[Hashable, PlainUnit],
) -> tuple[list[tuple[_Field, PlainQuantity]], list[SelectionConflict]]:
    converted: list[tuple[_Field, PlainQuantity]] = []
    blockers: list[SelectionConflict] = []

    for field in fields:
        try:
            target = field.quantity.to(candidate)
        except (DimensionalityError, OffsetUnitCalculusError, PintError) as exc:
            blockers.append(
                SelectionConflict(
                    "dimension",
                    field.key,
                    candidate,
                    f"field {field.label!r} cannot be converted to {candidate}: {exc}",
                )
            )
            continue

        if field.key not in fixed and field.precision is not None:
            value = _decimal_from_magnitude(target.magnitude)
            quantum = _quantum_for(registry, field, candidate, value)
            if quantum is not None:
                exact, rounded = _is_representable(value, quantum)
                if not exact:
                    blockers.append(
                        SelectionConflict(
                            "precision",
                            field.key,
                            candidate,
                            f"field {field.label!r} at {candidate} would round "
                            f"{value} to {rounded}, which cannot be verified "
                            "against the original value",
                        )
                    )
                    continue

        converted.append((field, target))

    return converted, blockers


def select_units(
    registry: GenericPlainRegistry,
    values: Any,
    allowed_units: Any = None,
    *,
    preferred_units: Any = None,
    precision: Any = None,
    groups: Any = None,
    fixed_units: Any = None,
) -> UnitSelection:
    """Choose display units for one or more business values.

    Parameters
    ----------
    registry:
        Registry used for parsing and conversion.  It is never modified.
    values:
        A mapping of field name to quantity, or a sequence of quantities.
        Entries may also be :class:`UnitField` instances or
        ``(quantity, allowed_units[, precision])`` tuples.
    allowed_units:
        Per-field unit lists.  When ``values`` is a mapping this may be a
        mapping keyed by the same names; for a sequence it is a sequence with
        one entry per value.
    preferred_units:
        Application-level candidate order.  Preferences that are not legal for
        the group are ignored.
    precision:
        Per-field output precision (decimal places, a quantum, a quantity, or a
        :class:`UnitPrecision`).  A candidate that would round a value into an
        unverifiable representation is rejected.
    groups:
        Explicit groups that must share one unit.  A mapping of group name to
        member keys, or a sequence of member-key sequences.  Fields that appear
        in overlapping groups are solved as one connected component.  If
        omitted, all values form one group.  With explicit groups, fields that
        are not in any group select their unit independently.
    fixed_units:
        Mapping of field key to a previously selected unit.  These fields are
        not re-normalized; when they belong to a shared group they constrain
        that group's choice.

    Returns
    -------
    UnitSelection
        Per-row conversions, originals, displayed values, and group units.

    Raises
    -------
    NoCommonUnitError
        If a connected group has no candidate satisfying all allow-lists,
        dimensional compatibility, fixed units, and precision declarations.
    """

    fields = _normalize_fields(registry, values, allowed_units, precision)
    if not fields:
        return UnitSelection((), {})

    components, labels, aliases = _normalize_groups(groups, fields)
    fixed = _normalize_fixed_units(registry, fixed_units, fields)

    group_units: dict[str, PlainUnit] = {}
    rows_by_key: dict[Hashable, SelectedValue] = {}

    for component in components:
        candidates, blockers = _candidate_order(
            registry, component, preferred_units, fixed
        )
        if not candidates:
            label = labels[component[0].key]
            raise NoCommonUnitError(
                label,
                tuple(field.key for field in component),
                tuple(blockers),
            )

        selected: PlainUnit | None = None
        candidate_blockers: list[list[SelectionConflict]] = []
        for candidate in candidates:
            converted, candidate_conflicts = _check_candidate(
                registry, component, candidate, fixed
            )
            if not candidate_conflicts:
                selected = candidate
                converted_by_key = {
                    field.key: converted_quantity
                    for field, converted_quantity in converted
                }
                break
            candidate_blockers.append(candidate_conflicts)

        if selected is None:
            label = labels[component[0].key]
            # Report the candidate that came closest to satisfying the group.
            nearest = min(candidate_blockers, key=len)
            reported = list(nearest)
            reported_keys = {blocker.key for blocker in reported}
            for field in component:
                if len(reported) >= 2:
                    break
                if field.key in reported_keys:
                    continue
                try:
                    allowed = [
                        _as_unit(registry, value)
                        for value in field.allowed_units
                    ]
                    allowed_text = _format_units(allowed)
                except Exception:
                    allowed_text = "<invalid allowed-unit list>"
                reported.append(
                    SelectionConflict(
                        "group_constraint",
                        field.key,
                        None,
                        f"field {field.label!r} (allowed: {allowed_text}) remains "
                        f"in the shared group {label!r} after precision and "
                        "compatibility checks",
                    )
                )
                reported_keys.add(field.key)
            raise NoCommonUnitError(
                label,
                tuple(field.key for field in component),
                tuple(reported),
            )

        label = labels[component[0].key]
        group_units[label] = selected
        for alias in aliases.get(component[0].key, ()):
            group_units[alias] = selected

        for field in component:
            converted_quantity = converted_by_key[field.key]
            displayed = converted_quantity
            exact = True

            if field.precision is not None and field.key not in fixed:
                value = _decimal_from_magnitude(converted_quantity.magnitude)
                quantum = _quantum_for(registry, field, selected, value)
                if quantum is not None:
                    exact, rounded = _is_representable(value, quantum)
                    displayed = _quantity_with_magnitude(
                        converted_quantity,
                        _magnitude_as_number(rounded),
                        selected,
                    )

            rows_by_key[field.key] = SelectedValue(
                key=field.key,
                original=field.quantity,
                quantity=converted_quantity,
                displayed=displayed,
                precision=field.precision,
                exact=exact,
                group=label,
            )

    ordered_rows = tuple(rows_by_key[field.key] for field in fields)
    return UnitSelection(ordered_rows, group_units)


choose_units = select_units
prefer_units = select_units

__all__ = [
    "SelectedValue",
    "SelectionConflict",
    "UnitField",
    "UnitPrecision",
    "UnitSelection",
    "choose_units",
    "prefer_units",
    "select_units",
]
