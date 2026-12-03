"""
pint.records
~~~~~~~~~~~~

Typed business records layered on top of Pint quantities.

Pint deliberately separates absolute temperatures (which use an affine
offset) from temperature differences (which only use a scale).  Real
business forms often predate that distinction and store both columns with
the same literal unit, for example ``degC``.  This module adds an explicit
role to a recorded value while leaving ordinary ``Quantity`` behavior
untouched.

The central rule is simple:

* a ``POINT`` is converted with Pint's absolute affine path;
* a ``DELTA`` is converted with Pint's delta/scale path;
* an undeclared role stays ``UNDETERMINED`` and cannot silently pick either
  path.

The module also keeps the original unit and conversion definition on the
record, supports reports that mix old and new sources, and provides a
revisioned store for checks whose inputs may be corrected later.

:copyright: 2025 by Pint Authors, see AUTHORS for more details.
:license: BSD, see LICENSE for more details.
"""

from __future__ import annotations

import copy
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal, ROUND_HALF_UP, localcontext
from enum import Enum
from fractions import Fraction
from typing import TYPE_CHECKING, Any

from .errors import (
    MeasurementRoleMismatchError,
    MeasurementUnitRoleConflictError,
    PintError,
    UndeterminedMeasurementRoleError,
)
from .util import UnitsContainer

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .facets.plain.quantity import PlainQuantity
    from .facets.plain.registry import GenericPlainRegistry


class MeasurementRole(str, Enum):
    """The business role of a recorded temperature quantity."""

    POINT = "point"
    DELTA = "delta"
    UNDETERMINED = "undetermined"

    def __str__(self) -> str:
        return self.value


_ROLE_ALIASES = {
    "point": MeasurementRole.POINT,
    "temperature": MeasurementRole.POINT,
    "absolute": MeasurementRole.POINT,
    "absolute_temperature": MeasurementRole.POINT,
    "temperature_point": MeasurementRole.POINT,
    "温点": MeasurementRole.POINT,
    "点温": MeasurementRole.POINT,
    "温度": MeasurementRole.POINT,
    "绝对温度": MeasurementRole.POINT,
    "delta": MeasurementRole.DELTA,
    "difference": MeasurementRole.DELTA,
    "temperature_difference": MeasurementRole.DELTA,
    "change": MeasurementRole.DELTA,
    "drop": MeasurementRole.DELTA,
    "decrease": MeasurementRole.DELTA,
    "variation": MeasurementRole.DELTA,
    "变化量": MeasurementRole.DELTA,
    "下降量": MeasurementRole.DELTA,
    "温差": MeasurementRole.DELTA,
    "温度差": MeasurementRole.DELTA,
    "undetermined": MeasurementRole.UNDETERMINED,
    "unknown": MeasurementRole.UNDETERMINED,
    "unspecified": MeasurementRole.UNDETERMINED,
    "": MeasurementRole.UNDETERMINED,
    "未确定": MeasurementRole.UNDETERMINED,
    "未知": MeasurementRole.UNDETERMINED,
}


def coerce_role(role: MeasurementRole | str | None) -> MeasurementRole:
    """Return a :class:`MeasurementRole` from common spellings."""

    if isinstance(role, MeasurementRole):
        return role
    if role is None:
        return MeasurementRole.UNDETERMINED
    key = str(role).strip().lower().replace("-", "_")
    try:
        return _ROLE_ALIASES[key]
    except KeyError as exc:
        raise ValueError(f"Unknown measurement role: {role!r}") from exc


def _as_decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, Fraction):
        return Decimal(value.numerator) / Decimal(value.denominator)
    if isinstance(value, bool):
        return Decimal(int(value))
    if isinstance(value, int):
        return Decimal(value)
    return Decimal(str(value))


def _application_registry():
    # Imported lazily to avoid a cycle while pint.__init__ is loading.
    from . import get_application_registry

    return get_application_registry()


def _is_delta_container(units: UnitsContainer) -> bool:
    return any(str(unit).startswith("delta_") for unit in units)


@dataclass(frozen=True)
class UnitDefinitionSnapshot:
    """A small, serializable affine snapshot of one unit definition."""

    unit: str
    canonical: str
    scale: Decimal
    offset: Decimal
    dimension: str
    is_multiplicative: bool
    definition_id: str | None = None

    @classmethod
    def from_registry(
        cls,
        registry,
        unit: str,
        definition_id: str | None = None,
    ) -> UnitDefinitionSnapshot | None:
        """Capture ``unit`` from ``registry`` without copying the registry."""

        container = registry.parse_units(str(unit), as_delta=False)._units
        if len(container) != 1:
            return None

        canonical, exponent = next(iter(container.items()))
        if exponent != 1:
            return None

        definition = registry._units.get(canonical)
        if definition is None:
            return None

        converter = definition.converter
        scale = _as_decimal(converter.scale)
        offset = _as_decimal(getattr(converter, "offset", 0))
        try:
            dimension = str(registry.get_dimensionality(container))
        except Exception:
            dimension = ""

        return cls(
            unit=str(unit),
            canonical=canonical,
            scale=scale,
            offset=offset,
            dimension=dimension,
            is_multiplicative=bool(definition.is_multiplicative),
            definition_id=definition_id or f"registry/{canonical}",
        )

    def with_definition_id(self, definition_id: str | None) -> UnitDefinitionSnapshot:
        return replace(self, definition_id=definition_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "unit": self.unit,
            "canonical": self.canonical,
            "scale": str(self.scale),
            "offset": str(self.offset),
            "dimension": self.dimension,
            "is_multiplicative": self.is_multiplicative,
            "definition_id": self.definition_id,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> UnitDefinitionSnapshot:
        return cls(
            unit=str(data["unit"]),
            canonical=str(data["canonical"]),
            scale=Decimal(str(data["scale"])),
            offset=Decimal(str(data["offset"])),
            dimension=str(data.get("dimension", "")),
            is_multiplicative=bool(data.get("is_multiplicative", False)),
            definition_id=data.get("definition_id"),
        )


class CalibrationVersion:
    """A numbered unit-definition set used by one or more records.

    A calibration can either wrap a registry snapshot, a handful of explicit
    definition snapshots, or both.  Records only need the definition of the
    unit they were recorded in; target definitions are taken from the
    registry supplied when a conversion is requested.
    """

    def __init__(
        self,
        version_id: str,
        registry=None,
        *,
        definitions: (
            Mapping[str, UnitDefinitionSnapshot]
            | Iterable[UnitDefinitionSnapshot]
            | None
        ) = None,
        snapshot_registry: bool = False,
    ) -> None:
        self.id = str(version_id)
        if registry is not None and snapshot_registry:
            registry = copy.deepcopy(registry)
        self.registry = registry
        self._definitions: dict[str, UnitDefinitionSnapshot] = {}

        if definitions is None:
            return
        if isinstance(definitions, Mapping):
            items = definitions.items()
        else:
            items = ((definition.unit, definition) for definition in definitions)
        for key, definition in items:
            self._definitions[str(key)] = definition
            self._definitions[definition.canonical] = definition

    @classmethod
    def from_registry(
        cls,
        version_id: str,
        registry,
        *,
        snapshot_registry: bool = True,
    ) -> CalibrationVersion:
        return cls(
            version_id, registry, snapshot_registry=snapshot_registry
        )

    def definition_for(self, unit: str) -> UnitDefinitionSnapshot:
        key = str(unit)
        if key in self._definitions:
            return self._definitions[key]

        if self.registry is not None:
            definition = UnitDefinitionSnapshot.from_registry(
                self.registry, key, definition_id=f"{self.id}/{key}"
            )
            if definition is not None:
                self._definitions[key] = definition
                self._definitions[definition.canonical] = definition
                return definition

        raise KeyError(f"No unit definition for {unit!r} in calibration {self.id!r}")

    def to_dict(self) -> dict[str, Any]:
        unique = {
            definition.canonical: definition
            for definition in self._definitions.values()
        }
        return {
            "id": self.id,
            "definitions": [definition.to_dict() for definition in unique.values()],
        }

    @classmethod
    def from_dict(
        cls, data: Mapping[str, Any], *, registry=None
    ) -> CalibrationVersion:
        definitions = [
            UnitDefinitionSnapshot.from_dict(item)
            for item in data.get("definitions", ())
        ]
        return cls(str(data["id"]), registry, definitions=definitions)

    def __repr__(self) -> str:
        return f"<CalibrationVersion {self.id!r}>"


def _snapshot_from_registry(
    registry,
    unit: str,
    *,
    calibration: CalibrationVersion | None = None,
    definition_id: str | None = None,
) -> UnitDefinitionSnapshot | None:
    if calibration is not None:
        try:
            snapshot = calibration.definition_for(unit)
        except KeyError:
            snapshot = None
        else:
            if definition_id is not None:
                snapshot = snapshot.with_definition_id(definition_id)
            return snapshot

    if registry is None:
        return None

    snapshot = UnitDefinitionSnapshot.from_registry(registry, unit)
    if snapshot is not None and definition_id is not None:
        snapshot = snapshot.with_definition_id(definition_id)
    return snapshot


def _delta_unit_for(registry, unit: str) -> str:
    """Return the delta spelling of ``unit`` in ``registry``."""

    delta_units = getattr(registry, "delta_units", None)
    if delta_units is not None:
        return str(delta_units(unit))

    container = registry.parse_units(str(unit), as_delta=False)._units
    result = registry.UnitsContainer()
    for name, exponent in container.items():
        if name.startswith("delta_"):
            result = result.add(name, exponent)
            continue
        definition = registry._units.get(name)
        if definition is None or definition.is_multiplicative:
            result = result.add(name, exponent)
            continue
        candidate = "delta_" + name
        if candidate not in registry._units:
            raise MeasurementUnitRoleConflictError("delta", container)
        result = result.add(candidate, exponent)
    return str(result)


def _is_explicit_delta(registry, unit: str) -> bool:
    if str(unit).strip().startswith("delta_"):
        return True
    try:
        container = registry.parse_units(str(unit), as_delta=False)._units
    except Exception:
        return False
    return _is_delta_container(container)


class RecordedQuantity:
    """A quantity plus an explicit point/change business role and provenance.

    ``RecordedQuantity`` is intentionally a wrapper, not a ``Quantity``
    subclass.  It can always expose the plain original quantity via
    :attr:`raw_quantity`; conversions create a new record and never mutate
    the original.
    """

    __slots__ = (
        "_magnitude",
        "_unit",
        "_role",
        "_registry",
        "_calibration",
        "_record_id",
        "_source_record_id",
        "_revision",
        "_metadata",
        "_definition",
        "_input_magnitude",
        "_input_unit",
        "_input_definition",
        "_requested_unit",
    )

    __hash__ = None

    def __init__(
        self,
        magnitude,
        unit: str,
        role: MeasurementRole | str | None = None,
        *,
        registry=None,
        calibration: CalibrationVersion | None = None,
        record_id: str | None = None,
        definition_id: str | None = None,
        definition: UnitDefinitionSnapshot | None = None,
        input_magnitude=None,
        input_unit: str | None = None,
        input_definition: UnitDefinitionSnapshot | None = None,
        requested_unit: str | None = None,
        source_record_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        revision: int = 0,
    ) -> None:
        if registry is None:
            if calibration is not None and calibration.registry is not None:
                registry = calibration.registry
            else:
                registry = _application_registry()

        self._registry = registry
        self._calibration = calibration
        self._magnitude = magnitude
        self._unit = str(unit)
        self._role = coerce_role(role)
        self._record_id = record_id
        self._source_record_id = source_record_id
        self._revision = int(revision)
        self._metadata = dict(metadata or {})
        self._requested_unit = str(
            requested_unit if requested_unit is not None else unit
        )

        self._input_magnitude = (
            magnitude if input_magnitude is None else input_magnitude
        )
        self._input_unit = str(input_unit if input_unit is not None else unit)

        if self._role is MeasurementRole.POINT and _is_explicit_delta(
            registry, self._unit
        ):
            raise MeasurementUnitRoleConflictError(self._role, self._unit)

        if definition is None:
            definition = _snapshot_from_registry(
                registry,
                self._unit,
                calibration=calibration,
                definition_id=definition_id,
            )
        self._definition = definition

        if input_definition is None:
            input_definition = _snapshot_from_registry(
                registry,
                self._input_unit,
                calibration=calibration,
                definition_id=definition_id,
            )
        self._input_definition = input_definition

    @classmethod
    def from_quantity(
        cls,
        quantity: PlainQuantity,
        role: MeasurementRole | str | None = None,
        *,
        calibration: CalibrationVersion | None = None,
        record_id: str | None = None,
        definition_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        original_unit: str | None = None,
    ) -> RecordedQuantity:
        return cls(
            quantity.magnitude,
            str(quantity.units),
            role,
            registry=quantity._REGISTRY,
            calibration=calibration,
            record_id=record_id,
            definition_id=definition_id,
            metadata=metadata,
            input_unit=original_unit,
        )

    @property
    def magnitude(self):
        return self._magnitude

    @property
    def unit(self) -> str:
        return self._unit

    @property
    def units(self):
        return self._registry.Unit(self._unit)

    @property
    def role(self) -> MeasurementRole:
        return self._role

    @property
    def kind(self) -> MeasurementRole:
        return self._role

    @property
    def registry(self):
        return self._registry

    @property
    def calibration(self) -> CalibrationVersion | None:
        return self._calibration

    @property
    def record_id(self) -> str | None:
        return self._record_id

    @property
    def source_record_id(self) -> str | None:
        return self._source_record_id

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def metadata(self) -> dict[str, Any]:
        return dict(self._metadata)

    @property
    def definition(self) -> UnitDefinitionSnapshot | None:
        return self._definition

    @property
    def input_definition(self) -> UnitDefinitionSnapshot | None:
        return self._input_definition

    @property
    def original_unit(self) -> str:
        return self._input_unit

    @property
    def original_magnitude(self):
        return self._input_magnitude

    @property
    def requested_unit(self) -> str:
        return self._requested_unit

    @property
    def definition_id(self) -> str | None:
        definition = self._input_definition or self._definition
        if definition is not None and definition.definition_id is not None:
            return definition.definition_id
        if self._calibration is not None:
            return self._calibration.id
        return None

    @property
    def is_point(self) -> bool:
        return self._role is MeasurementRole.POINT

    @property
    def is_delta(self) -> bool:
        return self._role is MeasurementRole.DELTA

    @property
    def is_undetermined(self) -> bool:
        return self._role is MeasurementRole.UNDETERMINED

    @property
    def raw_quantity(self) -> PlainQuantity:
        """The original quantity, with no role-driven conversion applied."""

        return self._registry.Quantity(self._input_magnitude, self._input_unit)

    @property
    def quantity(self) -> PlainQuantity:
        """The quantity represented by the current magnitude and unit."""

        return self._registry.Quantity(self._magnitude, self._unit)

    def _convert_affine(
        self,
        source: UnitDefinitionSnapshot,
        destination: UnitDefinitionSnapshot,
        role: MeasurementRole,
    ):
        value = _as_decimal(self._magnitude)
        with localcontext() as context:
            context.prec = max(28, len(str(value)) + 8)
            if role is MeasurementRole.POINT:
                reference = value * source.scale + source.offset
                return (reference - destination.offset) / destination.scale

            reference_delta = value * source.scale
            return reference_delta / destination.scale

    def to(
        self,
        target: str,
        *,
        role: MeasurementRole | str | None = None,
        registry=None,
    ) -> RecordedQuantity:
        """Convert this record to ``target`` while preserving its role.

        A point uses the absolute affine path.  A delta uses the scale-only
        path and reports a delta unit (for example ``delta_degree_Fahrenheit``).
        """

        effective_role = coerce_role(role) if role is not None else self._role
        if effective_role is MeasurementRole.UNDETERMINED:
            raise UndeterminedMeasurementRoleError(self)

        target_registry = registry or self._registry or _application_registry()
        if effective_role is MeasurementRole.POINT:
            target_container = target_registry.parse_units(
                str(target), as_delta=False
            )._units
            if _is_delta_container(target_container):
                raise MeasurementUnitRoleConflictError(effective_role, target)
            target_unit = str(target_container)
        else:
            target_unit = _delta_unit_for(target_registry, str(target))

        target_definition = UnitDefinitionSnapshot.from_registry(
            target_registry, target_unit
        )
        source_definition = self._definition
        direct = (
            source_definition is not None
            and target_definition is not None
            and source_definition.dimension == target_definition.dimension
            and source_definition.dimension
        )

        if direct:
            magnitude = self._convert_affine(
                source_definition, target_definition, effective_role
            )
        else:
            conversion_registry = (
                self._calibration.registry
                if self._calibration is not None
                and self._calibration.registry is not None
                else target_registry
            )
            if effective_role is MeasurementRole.POINT:
                quantity = conversion_registry.Quantity(
                    self._magnitude, self._unit
                ).to(target_unit)
            else:
                source_unit = _delta_unit_for(conversion_registry, self._unit)
                quantity = conversion_registry.Quantity(
                    self._magnitude, source_unit
                ).to(target_unit)
            magnitude = quantity.magnitude
            target_unit = str(quantity.units)
            target_definition = UnitDefinitionSnapshot.from_registry(
                conversion_registry, target_unit
            )

        metadata = dict(self._metadata)
        metadata.setdefault("converted_from_unit", self._unit)
        if self._record_id is not None:
            metadata.setdefault("converted_from_record", self._record_id)

        return self.__class__(
            magnitude,
            target_unit,
            effective_role,
            registry=target_registry,
            calibration=self._calibration,
            definition=target_definition,
            input_magnitude=self._input_magnitude,
            input_unit=self._input_unit,
            input_definition=self._input_definition,
            requested_unit=str(target),
            source_record_id=self._record_id or self._source_record_id,
            metadata=metadata,
            revision=self._revision,
        )

    def with_changes(
        self,
        *,
        role: MeasurementRole | str | None = None,
        magnitude=None,
        unit: str | None = None,
        calibration: CalibrationVersion | None = None,
        reason: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        bump_revision: bool = True,
    ) -> RecordedQuantity:
        """Return a revised record without changing this historical value."""

        new_role = self._role if role is None else coerce_role(role)
        new_magnitude = self._magnitude if magnitude is None else magnitude
        new_unit = self._unit if unit is None else str(unit)
        new_calibration = self._calibration if calibration is None else calibration

        stored_changed = magnitude is not None or unit is not None
        new_input_magnitude = new_magnitude if stored_changed else self._input_magnitude
        new_input_unit = new_unit if unit is not None else self._input_unit

        new_definition = _snapshot_from_registry(
            self._registry,
            new_unit,
            calibration=new_calibration,
            definition_id=self.definition_id,
        )
        new_input_definition = (
            new_definition
            if stored_changed
            else self._input_definition
        )

        combined = dict(self._metadata)
        combined.update(metadata or {})
        if reason is not None:
            combined["correction_reason"] = reason

        return self.__class__(
            new_magnitude,
            new_unit,
            new_role,
            registry=self._registry,
            calibration=new_calibration,
            definition=new_definition,
            input_magnitude=new_input_magnitude,
            input_unit=new_input_unit,
            input_definition=new_input_definition,
            requested_unit=self._requested_unit,
            source_record_id=self._source_record_id,
            metadata=combined,
            revision=self._revision + (1 if bump_revision else 0),
        )

    def _comparison_value(self) -> Decimal:
        if self._role is MeasurementRole.UNDETERMINED:
            raise UndeterminedMeasurementRoleError(self)

        if (
            self._definition is not None
            and self._definition.dimension == "[temperature]"
        ):
            if self._role is MeasurementRole.POINT:
                value = _as_decimal(self._magnitude)
                return value * self._definition.scale + self._definition.offset
            return _as_decimal(self._magnitude) * self._definition.scale

        base = "kelvin" if self._definition is not None else None
        if base is None:
            base_quantity = self.quantity.to_base_units()
            return _as_decimal(base_quantity.magnitude)
        return _as_decimal(self.to(base).magnitude)

    def _compare(self, other: Any, operator: Callable[[Decimal, Decimal], bool]):
        if not isinstance(other, RecordedQuantity):
            return NotImplemented
        if (
            self._role is MeasurementRole.UNDETERMINED
            or other.role is MeasurementRole.UNDETERMINED
        ):
            raise UndeterminedMeasurementRoleError(
                self if self._role is MeasurementRole.UNDETERMINED else other
            )
        if self._role is not other.role:
            raise MeasurementRoleMismatchError(self, other)
        return operator(self._comparison_value(), other._comparison_value())

    def __eq__(self, other: Any):
        return self._compare(other, lambda left, right: left == right)

    def __ne__(self, other: Any):
        result = self.__eq__(other)
        return result if result is NotImplemented else not result

    def __lt__(self, other: Any):
        return self._compare(other, lambda left, right: left < right)

    def __le__(self, other: Any):
        return self._compare(other, lambda left, right: left <= right)

    def __gt__(self, other: Any):
        return self._compare(other, lambda left, right: left > right)

    def __ge__(self, other: Any):
        return self._compare(other, lambda left, right: left >= right)

    def to_dict(self) -> dict[str, Any]:
        return {
            "magnitude": str(self._magnitude),
            "magnitude_type": type(self._magnitude).__name__,
            "unit": self._unit,
            "role": self._role.value,
            "requested_unit": self._requested_unit,
            "record_id": self._record_id,
            "source_record_id": self._source_record_id,
            "revision": self._revision,
            "calibration": (
                self._calibration.to_dict()
                if self._calibration is not None
                else None
            ),
            "definition": (
                self._definition.to_dict()
                if self._definition is not None
                else None
            ),
            "input_magnitude": str(self._input_magnitude),
            "input_magnitude_type": type(self._input_magnitude).__name__,
            "input_unit": self._input_unit,
            "input_definition": (
                self._input_definition.to_dict()
                if self._input_definition is not None
                else None
            ),
            "metadata": dict(self._metadata),
        }

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        *,
        registry=None,
        calibration: CalibrationVersion | None = None,
    ) -> RecordedQuantity:
        calibration_data = data.get("calibration")
        if calibration is None and calibration_data is not None:
            calibration = CalibrationVersion.from_dict(
                calibration_data, registry=registry
            )

        return cls(
            _decode_magnitude(data["magnitude"], data.get("magnitude_type")),
            str(data["unit"]),
            data.get("role"),
            registry=registry,
            calibration=calibration,
            record_id=data.get("record_id"),
            definition=(
                UnitDefinitionSnapshot.from_dict(data["definition"])
                if data.get("definition") is not None
                else None
            ),
            input_magnitude=_decode_magnitude(
                data.get("input_magnitude", data["magnitude"]),
                data.get("input_magnitude_type", data.get("magnitude_type")),
            ),
            input_unit=data.get("input_unit"),
            input_definition=(
                UnitDefinitionSnapshot.from_dict(data["input_definition"])
                if data.get("input_definition") is not None
                else None
            ),
            requested_unit=data.get("requested_unit"),
            source_record_id=data.get("source_record_id"),
            metadata=data.get("metadata"),
            revision=int(data.get("revision", 0)),
        )

    def to_tuple(self) -> tuple:
        """A compact reverse-read form; use :meth:`from_tuple` to restore it."""

        return (
            self._magnitude,
            self._unit,
            self._role.value,
            self.to_dict(),
        )

    @classmethod
    def from_tuple(
        cls,
        value: tuple,
        *,
        registry=None,
        calibration: CalibrationVersion | None = None,
    ) -> RecordedQuantity:
        if len(value) == 4 and isinstance(value[3], Mapping):
            return cls.from_dict(
                value[3], registry=registry, calibration=calibration
            )
        return cls(
            value[0],
            value[1],
            value[2],
            registry=registry,
            calibration=calibration,
            definition=value[3] if len(value) > 3 else None,
        )

    def __str__(self) -> str:
        return f"{self._magnitude} {self._unit} ({self._role.value})"

    def __repr__(self) -> str:
        return (
            f"<RecordedQuantity({self._magnitude!r}, {self._unit!r}, "
            f"{self._role.value!r}, from={self._input_unit!r})>"
        )


def _decode_magnitude(value: Any, type_name: str | None):
    if type_name == "Decimal":
        return Decimal(str(value))
    if type_name == "int":
        try:
            return int(value)
        except (TypeError, ValueError):
            return value
    if type_name == "float":
        return float(value)
    return value


@dataclass(frozen=True)
class ReportColumn:
    """One business column and, for old sources, its explicit role."""

    value: Any
    role: MeasurementRole | str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class ReportConversionResult:
    """Per-column conversion result.

    ``values`` contains every column that converted successfully and
    ``errors`` is keyed by the exact column that failed.
    """

    target: str
    values: dict[str, RecordedQuantity]
    errors: dict[str, Exception]
    columns: dict[str, ReportColumn]

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def field_errors(self) -> dict[str, Exception]:
        return dict(self.errors)

    def error_for(self, column: str) -> Exception | None:
        return self.errors.get(column)

    def require_ok(self) -> dict[str, RecordedQuantity]:
        if self.errors:
            raise ReportConversionError(self)
        return self.values

    def __getitem__(self, column: str) -> RecordedQuantity:
        return self.values[column]

    def get(self, column: str, default=None):
        return self.values.get(column, default)


class ReportConversionError(PintError):
    """Raised by :meth:`ReportConversionResult.require_ok`."""

    def __init__(self, result: ReportConversionResult) -> None:
        self.result = result

    def __str__(self) -> str:
        fields = ", ".join(
            f"{name}: {type(error).__name__}"
            for name, error in self.result.errors.items()
        )
        return f"Report conversion failed for: {fields}"


def _coerce_report_value(
    value: Any,
    role: MeasurementRole | str | None,
    *,
    registry,
    metadata: Mapping[str, Any] | None = None,
) -> RecordedQuantity:
    column_role = (
        MeasurementRole.UNDETERMINED
        if role is None
        else coerce_role(role)
    )

    if isinstance(value, RecordedQuantity):
        record = value
        if column_role is not MeasurementRole.UNDETERMINED:
            if record.role is MeasurementRole.UNDETERMINED:
                record = record.with_changes(
                    role=column_role, bump_revision=False
                )
            elif record.role is not column_role:
                raise MeasurementRoleMismatchError(record.role, column_role)
        return record

    if isinstance(value, Mapping):
        data = dict(value)
        if "magnitude" not in data and "value" in data:
            data["magnitude"] = data["value"]
        if "unit" not in data and "units" in data:
            data["unit"] = data["units"]
        record = RecordedQuantity.from_dict(data, registry=registry)
        if column_role is not MeasurementRole.UNDETERMINED:
            if record.role is MeasurementRole.UNDETERMINED:
                record = record.with_changes(
                    role=column_role, bump_revision=False
                )
            elif record.role is not column_role:
                raise MeasurementRoleMismatchError(record.role, column_role)
        return record

    if hasattr(value, "magnitude") and hasattr(value, "units"):
        return RecordedQuantity(
            value.magnitude,
            str(value.units),
            column_role,
            registry=getattr(value, "_REGISTRY", registry),
            metadata=metadata,
        )

    if isinstance(value, str):
        quantity = registry.Quantity(value)
        return RecordedQuantity.from_quantity(
            quantity, column_role, metadata=metadata
        )

    if isinstance(value, tuple) and len(value) == 2:
        return RecordedQuantity(
            value[0],
            value[1],
            column_role,
            registry=registry,
            metadata=metadata,
        )

    raise TypeError(f"Cannot interpret report column value: {value!r}")


class MaintenanceReport:
    """A maintenance form with named business columns."""

    def __init__(
        self,
        columns: Mapping[str, Any] | None = None,
        *,
        registry=None,
        **extra_columns: Any,
    ) -> None:
        if registry is None:
            registry = _application_registry()
        self.registry = registry
        self.columns: dict[str, ReportColumn] = {}
        if columns is not None:
            items = columns.items()
        else:
            items = ()
        for name, value in items:
            self.columns[str(name)] = (
                value if isinstance(value, ReportColumn) else ReportColumn(value)
            )
        for name, value in extra_columns.items():
            self.columns[str(name)] = (
                value if isinstance(value, ReportColumn) else ReportColumn(value)
            )

    @classmethod
    def from_legacy(
        cls,
        arrival: Any,
        cooling: Any,
        *,
        arrival_role: MeasurementRole | str | None = MeasurementRole.POINT,
        cooling_role: MeasurementRole | str | None = MeasurementRole.DELTA,
        registry=None,
        **extra_columns: Any,
    ) -> MaintenanceReport:
        columns = {
            "arrival": ReportColumn(arrival, arrival_role),
            "cooling": ReportColumn(cooling, cooling_role),
        }
        columns.update(extra_columns)
        return cls(columns, registry=registry)

    def to(
        self,
        target: str,
        *,
        registry=None,
        roles: Mapping[str, MeasurementRole | str | None] | None = None,
    ) -> ReportConversionResult:
        conversion_registry = registry or self.registry
        roles = roles or {}
        values: dict[str, RecordedQuantity] = {}
        errors: dict[str, Exception] = {}

        for name, column in self.columns.items():
            role = roles.get(name, column.role)
            try:
                record = _coerce_report_value(
                    column.value,
                    role,
                    registry=conversion_registry,
                    metadata=column.metadata,
                )
                values[name] = record.to(target, registry=conversion_registry)
            except Exception as exc:
                errors[name] = exc

        return ReportConversionResult(str(target), values, errors, dict(self.columns))

    def to_or_raise(
        self,
        target: str,
        *,
        registry=None,
        roles: Mapping[str, MeasurementRole | str | None] | None = None,
    ) -> dict[str, RecordedQuantity]:
        return self.to(target, registry=registry, roles=roles).require_ok()


@dataclass(frozen=True)
class RawQuantityView:
    """A plain original quantity together with its business role."""

    object_id: str
    role: MeasurementRole
    quantity: PlainQuantity
    original_unit: str
    record: RecordedQuantity


@dataclass(frozen=True)
class Segment:
    """Point and change readings for one object or work step."""

    object_id: str
    point: RecordedQuantity | None = None
    change: RecordedQuantity | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if self.point is not None and self.point.role is not MeasurementRole.POINT:
            raise MeasurementRoleMismatchError(self.point.role, MeasurementRole.POINT)
        if self.change is not None and self.change.role is not MeasurementRole.DELTA:
            raise MeasurementRoleMismatchError(
                self.change.role, MeasurementRole.DELTA
            )


class SegmentAggregate:
    """Aggregate per-segment changes while keeping raw point identities."""

    def __init__(self, segments: Iterable[Segment]) -> None:
        self.segments = tuple(segments)

    @property
    def points(self) -> tuple[RecordedQuantity, ...]:
        return tuple(
            segment.point
            for segment in self.segments
            if segment.point is not None
        )

    @property
    def changes(self) -> tuple[RecordedQuantity, ...]:
        return tuple(
            segment.change
            for segment in self.segments
            if segment.change is not None
        )

    def raw_quantities(self) -> tuple[RawQuantityView, ...]:
        """Return plain quantities, retaining which record was a point."""

        views: list[RawQuantityView] = []
        for segment in self.segments:
            if segment.point is not None:
                views.append(
                    RawQuantityView(
                        segment.object_id,
                        MeasurementRole.POINT,
                        segment.point.raw_quantity,
                        segment.point.original_unit,
                        segment.point,
                    )
                )
            if segment.change is not None:
                views.append(
                    RawQuantityView(
                        segment.object_id,
                        MeasurementRole.DELTA,
                        segment.change.raw_quantity,
                        segment.change.original_unit,
                        segment.change,
                    )
                )
        return tuple(views)

    def by_role(self) -> dict[MeasurementRole, tuple[RawQuantityView, ...]]:
        grouped: dict[MeasurementRole, list[RawQuantityView]] = {
            MeasurementRole.POINT: [],
            MeasurementRole.DELTA: [],
        }
        for view in self.raw_quantities():
            grouped[view.role].append(view)
        return {role: tuple(views) for role, views in grouped.items()}

    def total_change(self, target: str | None = None) -> RecordedQuantity:
        changes = self.changes
        if not changes:
            raise ValueError("Cannot aggregate an empty set of changes")

        target = target or changes[0].requested_unit
        converted = [change.to(target) for change in changes]
        total = sum((_as_decimal(item.magnitude) for item in converted), Decimal(0))

        template = converted[0]
        return RecordedQuantity(
            total,
            template.unit,
            MeasurementRole.DELTA,
            registry=template.registry,
            calibration=template.calibration,
            definition=template.definition,
            input_magnitude=total,
            input_unit=template.unit,
            input_definition=template.definition,
            requested_unit=target,
            metadata={"segment_ids": [segment.object_id for segment in self.segments]},
        )


@dataclass(frozen=True)
class CoolingDropCheck:
    """The result of comparing point differences with a reported drop."""

    start: RecordedQuantity
    end: RecordedQuantity
    reported: RecordedQuantity
    derived: RecordedQuantity
    derived_in_kelvin: Decimal
    reported_in_kelvin: Decimal
    difference: Decimal
    tolerance: Decimal
    passed: bool

    @property
    def status(self) -> str:
        return "pass" if self.passed else "fail"

    def receipt(self, precision: int = 3) -> DropCheckReceipt:
        return DropCheckReceipt(self, int(precision))


@dataclass(frozen=True)
class DropCheckReceipt:
    """A display rendering that never changes the underlying decision."""

    check: CoolingDropCheck
    precision: int = 3

    @property
    def passed(self) -> bool:
        return self.check.passed

    @property
    def status(self) -> str:
        return self.check.status

    def _format(self, value: Decimal, unit: str) -> str:
        quantum = Decimal(1).scaleb(-self.precision)
        rounded = value.quantize(quantum, rounding=ROUND_HALF_UP)
        return f"{rounded} {unit}"

    @property
    def derived_text(self) -> str:
        return self._format(self.check.derived_in_kelvin, "kelvin")

    @property
    def reported_text(self) -> str:
        return self._format(self.check.reported_in_kelvin, "kelvin")

    @property
    def difference_text(self) -> str:
        return self._format(self.check.difference, "kelvin")

    @property
    def tolerance_text(self) -> str:
        return self._format(self.check.tolerance, "kelvin")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "passed": self.passed,
            "precision": self.precision,
            "derived": self.derived_text,
            "reported": self.reported_text,
            "difference": self.difference_text,
            "tolerance": self.tolerance_text,
        }

    def __str__(self) -> str:
        return (
            f"{self.status}: derived {self.derived_text}, "
            f"reported {self.reported_text}, "
            f"difference {self.difference_text} "
            f"(tolerance {self.tolerance_text})"
        )


def check_cooling_drop(
    start: RecordedQuantity | Any,
    end: RecordedQuantity | Any,
    reported: RecordedQuantity | Any,
    *,
    tolerance=None,
    relative_tolerance: float | Decimal = 1e-9,
    absolute_tolerance: float | Decimal = 1e-12,
    registry=None,
) -> CoolingDropCheck:
    """Check a reported cooling change against two independently recorded points.

    Each point is converted to kelvin through *its own* calibration
    definition before subtraction.  The reported drop is also converted
    through its own definition.  No literal unit strings are rewritten to
    delta units and no already-rounded display values are compared.
    """

    registry = registry or _application_registry()
    start = _coerce_report_value(start, MeasurementRole.POINT, registry=registry)
    end = _coerce_report_value(end, MeasurementRole.POINT, registry=registry)
    reported = _coerce_report_value(
        reported, MeasurementRole.DELTA, registry=registry
    )

    start_kelvin = _as_decimal(start.to("kelvin").magnitude)
    end_kelvin = _as_decimal(end.to("kelvin").magnitude)
    derived_kelvin = start_kelvin - end_kelvin

    reported_kelvin = _as_decimal(
        reported.to("kelvin", role=MeasurementRole.DELTA).magnitude
    )
    difference = derived_kelvin - reported_kelvin

    if tolerance is None:
        relative = _as_decimal(relative_tolerance)
        absolute = _as_decimal(absolute_tolerance)
        tolerance = absolute + relative * max(
            Decimal(1), abs(reported_kelvin)
        )
    elif hasattr(tolerance, "magnitude") and hasattr(tolerance, "units"):
        tolerance_record = RecordedQuantity(
            tolerance.magnitude,
            str(tolerance.units),
            MeasurementRole.DELTA,
            registry=registry,
        )
        tolerance = _as_decimal(
            tolerance_record.to("kelvin", role=MeasurementRole.DELTA).magnitude
        )
    else:
        tolerance = _as_decimal(tolerance)

    derived = RecordedQuantity(
        derived_kelvin,
        "kelvin",
        MeasurementRole.DELTA,
        registry=registry,
        input_magnitude=derived_kelvin,
        input_unit="kelvin",
        metadata={
            "start_record": start.record_id,
            "end_record": end.record_id,
            "start_definition": start.definition_id,
            "end_definition": end.definition_id,
        },
    )

    return CoolingDropCheck(
        start=start,
        end=end,
        reported=reported,
        derived=derived,
        derived_in_kelvin=derived_kelvin,
        reported_in_kelvin=reported_kelvin,
        difference=difference,
        tolerance=tolerance,
        passed=abs(difference) <= tolerance,
    )


@dataclass(frozen=True)
class RecordRevision:
    """One immutable revision of a record in a :class:`RecordStore`."""

    record_id: str
    revision: int
    record: RecordedQuantity
    reason: str | None = None
    changed_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class CheckFailure:
    """A check raised an exception while being evaluated."""

    error_type: str
    message: str


@dataclass(frozen=True)
class CorrectionResult:
    """Which checks a correction re-evaluated, and their new results."""

    record_id: str
    revision: int
    rechecked: frozenset[str]
    unaffected: frozenset[str]
    results: Mapping[str, Any]


class RecordStore:
    """An append-only record store with dependency-aware check invalidation."""

    def __init__(self, registry=None) -> None:
        self.registry = registry or _application_registry()
        self._history: dict[str, list[RecordRevision]] = {}
        self._checks: dict[str, tuple[tuple[str, ...], Callable[..., Any]]] = {}
        self._dependents: dict[str, set[str]] = defaultdict(set)
        self._results: dict[str, Any] = {}

    def add(
        self,
        record_id: str,
        record: RecordedQuantity | Any,
        *,
        role: MeasurementRole | str | None = None,
        reason: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> RecordRevision:
        record_id = str(record_id)
        if record_id in self._history:
            raise ValueError(f"Record {record_id!r} already exists")
        record = _coerce_report_value(record, role, registry=self.registry)
        if metadata:
            record = record.with_changes(metadata=metadata, bump_revision=False)
        revision = RecordRevision(record_id, 0, record, reason, ())
        self._history[record_id] = [revision]
        return revision

    def get(self, record_id: str, revision: int | None = None) -> RecordedQuantity:
        history = self._history[str(record_id)]
        if revision is None:
            revision = len(history) - 1
        return history[revision].record

    def revisions(self, record_id: str) -> tuple[RecordRevision, ...]:
        return tuple(self._history[str(record_id)])

    def correct(
        self,
        record_id: str,
        *,
        role: MeasurementRole | str | None = None,
        magnitude=None,
        unit: str | None = None,
        calibration: CalibrationVersion | None = None,
        reason: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> CorrectionResult:
        record_id = str(record_id)
        old = self.get(record_id)
        new_record = old.with_changes(
            role=role,
            magnitude=magnitude,
            unit=unit,
            calibration=calibration,
            reason=reason,
            metadata=metadata,
        )

        changed = []
        if role is not None and coerce_role(role) is not old.role:
            changed.append("role")
        if magnitude is not None:
            changed.append("magnitude")
        if unit is not None:
            changed.append("unit")
        if calibration is not None and calibration is not old.calibration:
            changed.append("calibration")

        revision_number = len(self._history[record_id])
        revision = RecordRevision(
            record_id, revision_number, new_record, reason, tuple(changed)
        )
        self._history[record_id].append(revision)

        dependent = set(self._dependents.get(record_id, ()))
        all_checks = set(self._checks)
        unaffected = all_checks - dependent
        for check_id in dependent:
            self._results.pop(check_id, None)

        results = {
            check_id: self.evaluate(check_id) for check_id in dependent
        }
        return CorrectionResult(
            record_id=record_id,
            revision=revision_number,
            rechecked=frozenset(dependent),
            unaffected=frozenset(unaffected),
            results=results,
        )

    def register_check(
        self,
        check_id: str,
        record_ids: Iterable[str],
        evaluator: Callable[[dict[str, RecordedQuantity]], Any],
    ) -> None:
        check_id = str(check_id)
        dependencies = tuple(str(record_id) for record_id in record_ids)
        self._checks[check_id] = (dependencies, evaluator)
        self._results.pop(check_id, None)
        for record_id in dependencies:
            self._dependents[record_id].add(check_id)

    def evaluate(self, check_id: str) -> Any:
        check_id = str(check_id)
        if check_id in self._results:
            return self._results[check_id]

        dependencies, evaluator = self._checks[check_id]
        records = {record_id: self.get(record_id) for record_id in dependencies}
        try:
            result = evaluator(records)
        except Exception as exc:  # checks are data; keep the failure inspectable
            result = CheckFailure(type(exc).__name__, str(exc))
        self._results[check_id] = result
        return result

    def evaluate_all(self) -> dict[str, Any]:
        return {check_id: self.evaluate(check_id) for check_id in self._checks}


# Readable aliases for callers that use "record"/"typed quantity" terminology.
QuantityRole = MeasurementRole
TemperatureRole = MeasurementRole
QuantityRecord = RecordedQuantity
TemperatureRecord = RecordedQuantity


__all__ = (
    "MeasurementRoleMismatchError",
    "MeasurementUnitRoleConflictError",
    "UndeterminedMeasurementRoleError",
    "MeasurementRole",
    "QuantityRole",
    "TemperatureRole",
    "coerce_role",
    "UnitDefinitionSnapshot",
    "CalibrationVersion",
    "RecordedQuantity",
    "QuantityRecord",
    "TemperatureRecord",
    "ReportColumn",
    "ReportConversionResult",
    "ReportConversionError",
    "MaintenanceReport",
    "RawQuantityView",
    "Segment",
    "SegmentAggregate",
    "CoolingDropCheck",
    "DropCheckReceipt",
    "check_cooling_drop",
    "RecordRevision",
    "CheckFailure",
    "CorrectionResult",
    "RecordStore",
)
