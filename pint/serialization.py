"""
pint.serialization
~~~~~~~~~~~~~~~~~~

Optional, versioned save protocol for quantities.

The lightweight :meth:`pint.PlainQuantity.to_tuple` /
:meth:`pint.PlainQuantity.from_tuple` pair stores only the magnitude and the
unit names.  That is fine as long as a single registry (or identical
registries) are involved, but the archived values are silently reinterpreted
when the registry used at load time defines a same-named unit differently.

This module provides an opt-in alternative: :func:`dump_quantity` stores the
magnitude and unit names *together with* a snapshot of the exact unit
definitions (and their transitive dependencies) taken from the registry at
save time.  :func:`load_record` / :func:`load_records` then replay the record
against those recorded definitions, so the originally recorded value is
preserved and any disagreement with the current registry is reported on a
receipt instead of being applied silently.  Adopting the current registry
definitions always requires an explicit call to ``receipt.reinterpret()``.

:copyright: 2022 by Pint Authors, see AUTHORS for more details.
:license: BSD, see LICENSE for more details.
"""

from __future__ import annotations

import enum
import hashlib
import json
from dataclasses import dataclass
from typing import Any, Iterable

from .errors import is_dim

#: Value of the ``format`` key of a versioned record.
FORMAT = "pint.versioned_quantity"

#: Version of the record layout, for future evolution.
FORMAT_VERSION = 1


class SnapshotError(Exception):
    """Raised when a definition snapshot cannot be built or is inconsistent."""


class MissingDefinitionError(SnapshotError):
    """Raised when a record depends on a definition absent from its snapshot."""

    def __init__(self, unit_name: str):
        super().__init__(
            f"definition for {unit_name!r} is missing from the record snapshot"
        )
        self.unit_name = unit_name


class LoadStatus(enum.Enum):
    """Outcome of replaying a record."""

    #: Current registry definitions are identical to the recorded snapshot.
    VERIFIED = "verified"
    #: Recorded definitions differ from the current registry (or no registry
    #: was available to check); the value follows the recorded snapshot.
    PRESERVED = "preserved"
    #: The value was explicitly reinterpreted with current registry
    #: definitions; it is not the originally recorded value.
    REINTERPRETED = "reinterpreted"
    #: A required definition is missing from the snapshot; only the original
    #: magnitude and unit names are available for review.
    UNRESOLVED = "unresolved"
    #: Plain (unversioned) magnitude/units tuple loaded with the given registry.
    UNVERSIONED = "unversioned"
    #: The record could not be processed.
    ERROR = "error"


def _fmt_units(units: dict[str, Any]) -> str:
    if not units:
        return "dimensionless"
    parts = []
    for name, exp in sorted(units.items()):
        parts.append(str(name) if exp == 1 else f"{name} ** {exp}")
    return " * ".join(parts)

def _normalize_reference(reference: Any) -> dict[str, Any]:
    # References are stored as lists of [name, exponent] pairs so that records
    # stay JSON friendly, but accept plain mappings as well.
    if isinstance(reference, dict):
        return dict(reference)
    return {name: exp for name, exp in reference}


def _snapshot_definitions(registry, units) -> dict[str, dict[str, Any]]:
    """Collect the definitions of every unit in ``units``, transitively."""
    definitions: dict[str, dict[str, Any]] = {}
    stack = list(units)
    while stack:
        name = registry.get_name(stack.pop())
        if name in definitions:
            continue
        definition = registry._units[name]
        scale = getattr(definition.converter, "scale", None)
        if scale is None or not definition.converter.is_multiplicative:
            raise SnapshotError(
                f"cannot snapshot unit {name!r}: "
                "only multiplicative units are supported"
            )
        reference = dict(definition.reference)
        definitions[name] = {"scale": scale, "reference": reference}
        for ref_name in reference:
            if not is_dim(ref_name) and ref_name not in definitions:
                stack.append(ref_name)
    return definitions


def _snapshot_identity(definitions: dict[str, dict[str, Any]]) -> str:
    """A stable fingerprint of a definition snapshot (its version identity)."""
    payload = json.dumps(definitions, sort_keys=True, default=repr)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def _expand(definitions: dict[str, dict[str, Any]], units: dict[str, Any]):
    """Expand ``units`` using only the recorded ``definitions``.

    Returns a ``(factor, root_units)`` pair such that the quantity equals
    ``factor`` times the product of the root (base) units.
    """
    factor = 1
    root: dict[str, Any] = {}

    def recurse(name, exp, path):
        nonlocal factor
        try:
            definition = definitions[name]
        except KeyError:
            raise MissingDefinitionError(name) from None
        if name in path:
            raise SnapshotError(f"cyclic definition involving {name!r}")
        reference = _normalize_reference(definition["reference"])
        if all(is_dim(ref_name) for ref_name in reference):
            root[name] = root.get(name, 0) + exp
        factor = factor * definition["scale"] ** exp
        for ref_name, ref_exp in reference.items():
            if not is_dim(ref_name):
                recurse(ref_name, exp * ref_exp, path | {name})

    for name, exp in units.items():
        recurse(name, exp, frozenset())
    return factor, root


def _verify_against_registry(registry, name, snap_definition):
    """Compare one recorded definition with the current registry.

    Returns "same", "different" or "missing".
    """
    try:
        canonical = registry.get_name(name)
    except Exception:
        return "missing"
    if canonical != name:
        return "different"
    try:
        definition = registry._units[canonical]
    except KeyError:
        return "missing"
    scale = getattr(definition.converter, "scale", None)
    if scale != snap_definition["scale"]:
        return "different"
    if dict(definition.reference) != _normalize_reference(snap_definition["reference"]):
        return "different"
    return "same"

@dataclass
class LoadReceipt:
    """The auditable outcome of replaying a record.

    Always carries the originally recorded ``magnitude`` and ``units`` so the
    raw data stays reviewable regardless of the outcome.
    """

    status: LoadStatus
    magnitude: Any = None
    units: tuple = ()
    identity: str | None = None
    label: str | None = None
    quantity: Any = None
    root_magnitude: Any = None
    root_units: dict | None = None
    differences: tuple = ()
    missing: tuple = ()
    previous: "LoadReceipt | None" = None
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status is not LoadStatus.ERROR

    def __str__(self) -> str:
        return self.message or self.status.value

    def reinterpret(self, registry) -> "LoadReceipt":
        """Explicitly reinterpret the record with ``registry`` definitions.

        The returned receipt has status ``REINTERPRETED`` and links back to
        this receipt via ``previous`` so both conclusions can be reviewed.
        """
        try:
            units_container = registry.UnitsContainer(dict(self.units))
            quantity = registry.Quantity(self.magnitude, units_container)
            factor, root = registry._get_root_units(units_container)
        except Exception as exc:
            return LoadReceipt(
                status=LoadStatus.ERROR,
                magnitude=self.magnitude,
                units=self.units,
                identity=self.identity,
                label=self.label,
                previous=self,
                message=(
                    f"cannot reinterpret {self.magnitude} "
                    f"{_fmt_units(dict(self.units))} with the given registry: {exc}"
                ),
            )
        root_units = dict(root)
        root_magnitude = self.magnitude * factor
        if self.root_magnitude is not None:
            recorded = f"{self.root_magnitude} {_fmt_units(self.root_units)}"
        else:
            recorded = f"{self.magnitude} {_fmt_units(dict(self.units))} (unresolved)"
        return LoadReceipt(
            status=LoadStatus.REINTERPRETED,
            magnitude=self.magnitude,
            units=self.units,
            identity=self.identity,
            label=self.label,
            quantity=quantity,
            root_magnitude=root_magnitude,
            root_units=root_units,
            previous=self,
            message=(
                f"reinterpreted: {self.magnitude} {_fmt_units(dict(self.units))} is "
                f"{root_magnitude} {_fmt_units(root_units)} under the current "
                f"registry definitions; the recorded value was {recorded}. "
                "This is a reinterpretation, not the originally recorded value."
            ),
        )


def dump_quantity(quantity, registry_label: str | None = None) -> dict:
    """Serialize ``quantity`` together with its registry definition snapshot.

    The returned record is a plain dict of builtin types (as long as the
    magnitude is one), suitable for pickle, JSON, yaml, etc.
    """
    registry = quantity._REGISTRY
    units = dict(quantity._units)
    definitions = _snapshot_definitions(registry, units)
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "registry": {
            "label": registry_label,
            "identity": _snapshot_identity(definitions),
        },
        "magnitude": quantity.magnitude,
        "units": [[name, exp] for name, exp in units.items()],
        "definitions": {
            name: {
                "scale": definition["scale"],
                "reference": [
                    [ref_name, ref_exp]
                    for ref_name, ref_exp in definition["reference"].items()
                ],
            }
            for name, definition in definitions.items()
        },
    }


def is_versioned_record(record: Any) -> bool:
    return isinstance(record, dict) and record.get("format") == FORMAT

def load_record(record, registry=None, _cache: dict | None = None) -> LoadReceipt:
    """Replay one record, returning a :class:`LoadReceipt`.

    ``record`` may be a versioned record produced by :func:`dump_quantity` or
    a plain ``(magnitude, units)`` tuple as produced by ``to_tuple``.  When
    ``registry`` is None, no conversion against the machine's registry is
    attempted: the recorded magnitude and units are reported as-is.
    """
    if not is_versioned_record(record):
        return _load_unversioned(record, registry)
    try:
        return _load_versioned(record, registry, _cache)
    except Exception as exc:  # defensive: malformed records must not raise
        return LoadReceipt(
            status=LoadStatus.ERROR,
            message=f"could not load versioned record: {exc}",
        )


def load_records(records: Iterable, registry=None) -> list[LoadReceipt]:
    """Replay a sequence of records, one receipt per record.

    Records may mix different snapshot identities and plain unversioned
    tuples.  A failing record yields an ERROR receipt and never affects the
    other records.  Definition checks are cached per (snapshot identity, unit
    name), so a name parsed from another record is only reused after its
    underlying version has been verified to match.
    """
    cache: dict = {}
    receipts = []
    for record in records:
        try:
            receipts.append(load_record(record, registry=registry, _cache=cache))
        except Exception as exc:  # pragma: no cover - load_record is defensive
            receipts.append(
                LoadReceipt(
                    status=LoadStatus.ERROR,
                    message=f"could not load record: {exc}",
                )
            )
    return receipts


def _load_unversioned(record, registry) -> LoadReceipt:
    if not isinstance(record, (tuple, list)) or len(record) != 2:
        return LoadReceipt(
            status=LoadStatus.ERROR,
            message=(
                "not a versioned record nor a (magnitude, units) tuple: "
                f"{record!r}"
            ),
        )
    magnitude, units = record
    units = tuple(tuple(pair) for pair in units)
    if registry is None:
        return LoadReceipt(
            status=LoadStatus.ERROR,
            magnitude=magnitude,
            units=units,
            message="a registry is required to load an unversioned quantity tuple",
        )
    try:
        quantity = registry.Quantity.from_tuple((magnitude, tuple(units)))
    except Exception as exc:
        return LoadReceipt(
            status=LoadStatus.ERROR,
            magnitude=magnitude,
            units=units,
            message=f"could not load unversioned quantity: {exc}",
        )
    return LoadReceipt(
        status=LoadStatus.UNVERSIONED,
        magnitude=magnitude,
        units=units,
        quantity=quantity,
        message=(
            f"unversioned: {magnitude} {_fmt_units(dict(units))} loaded with the "
            "current registry definitions (no snapshot recorded)"
        ),
    )


def _load_versioned(record, registry, cache) -> LoadReceipt:
    if record.get("format_version") != FORMAT_VERSION:
        raise SnapshotError(
            f"unsupported record format version {record.get('format_version')!r}"
        )
    info = record.get("registry") or {}
    identity = info.get("identity")
    label = info.get("label")
    magnitude = record["magnitude"]
    units = tuple(tuple(pair) for pair in record["units"])
    definitions = {
        name: {
            "scale": definition["scale"],
            "reference": _normalize_reference(definition["reference"]),
        }
        for name, definition in record["definitions"].items()
    }

    try:
        factor, root = _expand(definitions, dict(units))
    except MissingDefinitionError as exc:
        return LoadReceipt(
            status=LoadStatus.UNRESOLVED,
            magnitude=magnitude,
            units=units,
            identity=identity,
            label=label,
            missing=(exc.unit_name,),
            message=(
                f"unresolved: {magnitude} {_fmt_units(dict(units))} kept as "
                f"recorded; definition for {exc.unit_name!r} is missing from the "
                "snapshot, no conversion was applied"
            ),
        )
    root_magnitude = magnitude * factor

    if registry is None:
        return LoadReceipt(
            status=LoadStatus.PRESERVED,
            magnitude=magnitude,
            units=units,
            identity=identity,
            label=label,
            root_magnitude=root_magnitude,
            root_units=root,
            message=(
                f"preserved: {magnitude} {_fmt_units(dict(units))} = "
                f"{root_magnitude} {_fmt_units(root)} per the recorded "
                "definitions; no registry was given, so nothing was converted"
            ),
        )

    differences = []
    missing = []
    for name, definition in definitions.items():
        key = (identity, name)
        if cache is not None and key in cache:
            verdict = cache[key]
        else:
            verdict = _verify_against_registry(registry, name, definition)
            if cache is not None:
                cache[key] = verdict
        if verdict == "different":
            differences.append(name)
        elif verdict == "missing":
            missing.append(name)

    if not differences and not missing:
        quantity = registry.Quantity(magnitude, registry.UnitsContainer(dict(units)))
        return LoadReceipt(
            status=LoadStatus.VERIFIED,
            magnitude=magnitude,
            units=units,
            identity=identity,
            label=label,
            quantity=quantity,
            root_magnitude=root_magnitude,
            root_units=root,
            message=(
                f"verified: {magnitude} {_fmt_units(dict(units))} = "
                f"{root_magnitude} {_fmt_units(root)}; recorded definitions "
                "match the current registry"
            ),
        )

    try:
        quantity = registry.Quantity(root_magnitude, registry.UnitsContainer(root))
    except Exception:
        quantity = None
    parts = []
    if differences:
        parts.append(
            "defined differently in the current registry: "
            + ", ".join(repr(name) for name in differences)
        )
    if missing:
        parts.append(
            "not defined in the current registry: "
            + ", ".join(repr(name) for name in missing)
        )
    return LoadReceipt(
        status=LoadStatus.PRESERVED,
        magnitude=magnitude,
        units=units,
        identity=identity,
        label=label,
        quantity=quantity,
        root_magnitude=root_magnitude,
        root_units=root,
        differences=tuple(differences),
        missing=tuple(missing),
        message=(
            f"preserved: {magnitude} {_fmt_units(dict(units))} = "
            f"{root_magnitude} {_fmt_units(root)} per the recorded definitions "
            f"({'; '.join(parts)}); call reinterpret(registry) to explicitly "
            "adopt the current definitions"
        ),
    )
