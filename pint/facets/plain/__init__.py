"""
pint.facets.plain
~~~~~~~~~~~~~~~~~

Base implementation for registry, units and quantities.

:copyright: 2022 by Pint Authors, see AUTHORS for more details.
:license: BSD, see LICENSE for more details.
"""

from __future__ import annotations

from .definitions import (
    AliasDefinition,
    DefaultsDefinition,
    DimensionDefinition,
    PrefixDefinition,
    ScaleConverter,
    UnitDefinition,
)
from .objects import PlainQuantity, PlainUnit
from .quantity import MagnitudeT
from .registry import GenericPlainRegistry, PlainRegistry, QuantityT, UnitT
from .selection import (
    SelectedValue,
    SelectionConflict,
    UnitField,
    UnitPrecision,
    UnitSelection,
)

__all__ = [
    "GenericPlainRegistry",
    "PlainUnit",
    "PlainQuantity",
    "PlainRegistry",
    "AliasDefinition",
    "DefaultsDefinition",
    "DimensionDefinition",
    "PrefixDefinition",
    "ScaleConverter",
    "UnitDefinition",
    "QuantityT",
    "UnitT",
    "MagnitudeT",
    "SelectedValue",
    "SelectionConflict",
    "UnitField",
    "UnitPrecision",
    "UnitSelection",
]
