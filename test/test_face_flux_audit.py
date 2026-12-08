import json

import pytest

from face_flux_audit.mesh_factory import (
    MeshOrientationError,
    load_named_topology,
    parse_mesh_text,
    physical_face_key,
    render_mesh_text,
)


def test_mesh_variants_have_expected_orientation():
    regular = load_named_topology("regular")
    mixed = load_named_topology("mixed_reversed")
    renumbered = load_named_topology("renumbered")

    assert regular.orientation["status"] == "regular"
    assert regular.orientation["negative_element_count"] == 0
    assert mixed.orientation["status"] == "mixed_reversible"
    assert mixed.orientation["negative_element_count"] == 1
    assert renumbered.orientation["status"] == "regular"
    assert renumbered.elements[0][1] == (1, 2, 5, 4)


def test_reversed_and_renumbered_mesh_share_physical_interior_face():
    regular = parse_mesh_text(render_mesh_text("regular"))
    mixed = parse_mesh_text(render_mesh_text("mixed_reversed"))
    renumbered = parse_mesh_text(render_mesh_text("renumbered"))

    interior_vertices = [[1.0, 0.0], [1.0, 1.0]]
    expected_key = physical_face_key(interior_vertices)

    regular_keys = [
        physical_face_key(
            [list(regular.vertices[vertex]) for vertex in face]
        )
        for face in ((0, 1), (1, 4), (4, 3), (3, 0), (1, 2), (2, 5), (5, 4))
    ]
    mixed_keys = [
        physical_face_key(
            [list(mixed.vertices[vertex]) for vertex in face]
        )
        for face in ((0, 1), (1, 4), (4, 3), (3, 0), (1, 2), (2, 5), (5, 4))
    ]
    renumbered_keys = [
        physical_face_key(
            [list(renumbered.vertices[vertex]) for vertex in face]
        )
        for face in ((1, 2), (2, 5), (5, 4), (0, 1), (1, 4), (4, 3), (3, 0))
    ]

    assert expected_key in regular_keys
    assert expected_key in mixed_keys
    assert expected_key in renumbered_keys


def test_illegal_repeated_orientation_is_rejected_without_partial_report():
    with pytest.raises(MeshOrientationError, match="repeats a vertex"):
        load_named_topology("illegal_repeated")

    topology = parse_mesh_text(render_mesh_text("illegal_repeated"))
    assert topology.orientation["valid"] is False
    assert topology.orientation["status"] == "invalid"


def test_audit_end_to_end_with_serial_pymfem(tmp_path):
    pytest.importorskip("mfem.ser")
    from face_flux_audit.flux_audit import run_audit

    result = run_audit(
        tmp_path,
        variants=["regular", "mixed_reversed", "renumbered"],
        modes=["standard", "hybrid"],
    )
    assert result["success"] is True

    report = json.loads((tmp_path / "face_flux_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "pass"
    assert report["checks"]["solver_mode_max_flux_diff"] <= 1.0e-6
    assert report["checks"]["mesh_variant_physical_max_diff"] <= 1.0e-9
    assert report["checks"]["interior_outward_cancellation_max_abs"] <= 1.0e-9
    assert report["checks"]["fixed_boundary_flux_aligned"] is True
    assert report["invalid_orientation"]["rejected"] is True
    assert (tmp_path / "face_flux_faces.csv").is_file()
    assert (tmp_path / "invalid_orientation.json").is_file()
