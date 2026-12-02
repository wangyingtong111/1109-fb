"""Tests for the selective shared-reference graph reading mode."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pytest
from attrs import define, frozen

from cattrs import Converter
from cattrs.graph import (
    DuplicateNodeIdError,
    GraphReader,
    GraphStructureError,
    NodeTypeMismatchError,
    UnknownNodeReferenceError,
    transform_graph_error,
)


@define
class Role:
    name: str
    lead: Optional["Role"] = None
    backup: Optional["Role"] = None


@define
class Department:
    title: str
    roles: list[Role]


@frozen
class FrozenRole:
    name: str
    peer: Optional["FrozenRole"] = None


@dataclass
class DataRole:
    name: str
    partner: Optional["DataRole"] = None


@define
class Other:
    label: str


@define
class TwoKinds:
    role: Role
    other: Other


# ---------------------------------------------------------------------------
# Identity and round-tripping
# ---------------------------------------------------------------------------
def test_shared_roles_keep_identity_and_export_once():
    reader = GraphReader(Converter(), Role)
    document = {
        "title": "eng",
        "roles": [
            {"id": 1, "name": "A", "lead": {"ref": 2}},
            {"id": 2, "name": "B", "backup": {"ref": 1}},
        ],
    }

    department = reader.read(document, Department)
    role_a, role_b = department.roles

    assert role_a.lead is role_b
    assert role_b.backup is role_a

    exported = reader.write(department)
    assert exported["roles"][0]["lead"] == {"ref": 2}
    assert exported["roles"][1]["backup"] == {"ref": 1}
    assert sum("id" in node for node in exported["roles"]) == 2


def test_forward_references_resolve_to_same_instance():
    reader = GraphReader(Converter(), Role)
    document = {
        "title": "eng",
        "roles": [
            {"id": 1, "name": "A", "backup": {"ref": 2}},
            {"id": 2, "name": "B", "lead": {"ref": 1}},
        ],
    }
    role_a, role_b = reader.read(document, Department).roles
    assert role_a.backup is role_b
    assert role_b.lead is role_a


def test_self_references_resolve_to_own_instance():
    reader = GraphReader(Converter(), Role)
    document = {
        "title": "eng",
        "roles": [{"id": 1, "name": "A", "lead": {"ref": 1}}],
    }
    (role,) = reader.read(document, Department).roles
    assert role.lead is role


def test_frozen_nodes_share_identity():
    reader = GraphReader(Converter(), FrozenRole)
    document = [
        {"id": 1, "name": "A", "peer": {"ref": 2}},
        {"id": 2, "name": "B", "peer": {"ref": 1}},
    ]
    nodes = reader.read(document, list[FrozenRole])
    assert nodes[0].peer is nodes[1]
    assert nodes[1].peer is nodes[0]


def test_dataclass_nodes_share_identity():
    reader = GraphReader(Converter(), DataRole)
    document = [
        {"id": "a", "name": "A", "partner": {"ref": "b"}},
        {"id": "b", "name": "B", "partner": {"ref": "a"}},
    ]
    nodes = reader.read(document, list[DataRole])
    assert nodes[0].partner is nodes[1]
    assert nodes[1].partner is nodes[0]


# ---------------------------------------------------------------------------
# Selective mode: ordinary data needs no identifiers
# ---------------------------------------------------------------------------
def test_plain_data_structures_without_identifiers():
    converter = Converter()
    reader = GraphReader(converter, Role)
    document = {
        "title": "eng",
        "roles": [{"name": "A", "lead": {"name": "B"}}],
    }
    department = reader.read(document, Department)
    assert department.roles[0].lead.name == "B"

    # The source converter is left untouched.
    assert converter.structure({"name": "A"}, Role).name == "A"


def test_repeated_reads_do_not_reuse_instances():
    reader = GraphReader(Converter(), Role)
    document = {"title": "eng", "roles": [{"id": 1, "name": "A"}]}
    first = reader.read(document, Department)
    second = reader.read(document, Department)
    assert first.roles[0] is not second.roles[0]
    assert first.roles[0] == second.roles[0]


# ---------------------------------------------------------------------------
# Error reporting
# ---------------------------------------------------------------------------
def test_unknown_reference_reports_the_reference_path():
    reader = GraphReader(Converter(), Role)
    document = {
        "title": "eng",
        "roles": [{"id": 1, "name": "A", "lead": {"ref": 99}}],
    }
    with pytest.raises(GraphStructureError) as exc_info:
        reader.read(document, Department)
    assert isinstance(exc_info.value.exceptions[0], UnknownNodeReferenceError)
    messages = transform_graph_error(exc_info.value)
    assert any("$.roles[0].lead" in m for m in messages)


def test_duplicate_identifier_lists_both_definition_sources():
    reader = GraphReader(Converter(), Role)
    document = {
        "title": "eng",
        "roles": [
            {"id": 1, "name": "A"},
            {"id": 1, "name": "A again"},
        ],
    }
    with pytest.raises(GraphStructureError) as exc_info:
        reader.read(document, Department)
    duplicate = next(
        exc
        for exc in exc_info.value.exceptions
        if isinstance(exc, DuplicateNodeIdError)
    )
    assert duplicate.sources == ["$.roles[0]", "$.roles[1]"]


def test_field_type_error_keeps_document_path():
    reader = GraphReader(Converter(), Role)
    document = {
        "title": "eng",
        "roles": [{"id": 1, "name": 123}],
    }
    with pytest.raises(GraphStructureError) as exc_info:
        reader.read(document, Department)
    messages = transform_graph_error(exc_info.value)
    assert any("$.roles[0].name" in m for m in messages)


def test_missing_required_field_is_reported():
    reader = GraphReader(Converter(), Role)
    document = {"title": "eng", "roles": [{"id": 1}]}
    with pytest.raises(GraphStructureError) as exc_info:
        reader.read(document, Department)
    messages = transform_graph_error(exc_info.value)
    assert any("$.roles[0].name" in m for m in messages)


def test_independent_errors_are_all_reported():
    reader = GraphReader(Converter(), Role)
    document = {
        "title": "eng",
        "roles": [
            {"id": 1, "name": "A", "lead": {"ref": 99}},
            {"id": 2, "name": 456},
        ],
    }
    with pytest.raises(GraphStructureError) as exc_info:
        reader.read(document, Department)
    messages = transform_graph_error(exc_info.value)
    assert any("$.roles[0].lead" in m for m in messages)
    assert any("$.roles[1].name" in m for m in messages)


def test_reference_type_mismatch_reports_reference_site():
    reader = GraphReader(Converter(), (Role, Other))
    document = {
        "role": {"id": 7, "name": "A"},
        "other": {"ref": 7},
    }
    with pytest.raises(GraphStructureError) as exc_info:
        reader.read(document, TwoKinds)
    mismatch = next(
        exc
        for exc in exc_info.value.exceptions
        if isinstance(exc, NodeTypeMismatchError)
    )
    assert mismatch.path == "$.other"


def test_failed_read_does_not_leak_placeholder_or_state():
    reader = GraphReader(Converter(), Role)
    bad = {
        "title": "eng",
        "roles": [{"id": 1, "name": "A", "lead": {"ref": 2}}],
    }
    with pytest.raises(GraphStructureError):
        reader.read(bad, Department)

    ok = reader.read(
        {"title": "eng", "roles": [{"id": 1, "name": "A"}]}, Department
    )
    assert ok.roles[0].name == "A"


def test_custom_id_and_ref_keys():
    reader = GraphReader(
        Converter(), Role, id_key="node_id", ref_key="node_ref"
    )
    document = {
        "title": "eng",
        "roles": [
            {"node_id": "x", "name": "A", "lead": {"node_ref": "y"}},
            {"node_id": "y", "name": "B", "backup": {"node_ref": "x"}},
        ],
    }
    role_a, role_b = reader.read(document, Department).roles
    assert role_a.lead is role_b
    exported = reader.write(reader.read(document, Department))
    assert exported["roles"][0]["lead"] == {"node_ref": "y"}
