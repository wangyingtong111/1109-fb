"""Deterministic small quadrilateral meshes and topology orientation checks.

The sample domain is the unit-height rectangle [0, 2] x [0, 1], split into
two unit squares.  The manufactured field ``q(x, y) = (x, y)`` belongs to the
lowest-order Raviart-Thomas space on the axis-aligned cells.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

QUADRILATERAL_GEOMETRY = 3
SEGMENT_GEOMETRY = 1
QUAD_EDGE_LOCAL_PAIRS = ((0, 1), (1, 2), (2, 3), (3, 0))

DOMAIN_BOUNDS = (0.0, 0.0, 2.0, 1.0)
BASE_VERTICES = (
    (0.0, 0.0),
    (1.0, 0.0),
    (2.0, 0.0),
    (0.0, 1.0),
    (1.0, 1.0),
    (2.0, 1.0),
)

REGULAR_ELEMENTS = (
    (1, (0, 1, 4, 3)),
    (1, (1, 2, 5, 4)),
)
MIXED_REVERSED_ELEMENTS = (
    (1, (0, 1, 4, 3)),
    (1, (1, 4, 5, 2)),
)
RENUMBERED_ELEMENTS = (
    (1, (1, 2, 5, 4)),
    (1, (0, 1, 4, 3)),
)
ILLEGAL_REPEATED_ELEMENTS = (
    (1, (0, 1, 4, 3)),
    (1, (1, 2, 5, 1)),
)

BOUNDARY_SEGMENTS = (
    (1, (0, 1)),
    (1, (1, 2)),
    (1, (2, 5)),
    (1, (5, 4)),
    (1, (4, 3)),
    (1, (3, 0)),
)

VARIANTS = {
    "regular": {
        "elements": REGULAR_ELEMENTS,
        "description": "Two consistently oriented, ordered unit quads.",
        "expected_status": "regular",
    },
    "mixed_reversed": {
        "elements": MIXED_REVERSED_ELEMENTS,
        "description": "The right neighbor has its local vertex cycle reversed.",
        "expected_status": "mixed_reversible",
    },
    "renumbered": {
        "elements": RENUMBERED_ELEMENTS,
        "description": "Only element records/IDs are exchanged; geometry is unchanged.",
        "expected_status": "regular",
    },
    "illegal_repeated": {
        "elements": ILLEGAL_REPEATED_ELEMENTS,
        "description": "A declared quadrilateral repeats a vertex and has no valid four-corner topology.",
        "expected_status": "invalid",
    },
}


class MeshOrientationError(ValueError):
    """Raised when a mesh cannot be treated as a valid oriented grid."""


@dataclass(frozen=True)
class MeshTopology:
    variant: str
    text: str
    vertices: tuple[tuple[float, float], ...]
    elements: tuple[tuple[int, tuple[int, ...]], ...]
    boundary: tuple[tuple[int, tuple[int, ...]], ...]
    orientation: dict[str, Any]

    @property
    def sha256(self) -> str:
        return mesh_text_sha256(self.text)


def mesh_text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def render_mesh_text(variant: str) -> str:
    try:
        spec = VARIANTS[variant]
    except KeyError as exc:
        raise MeshOrientationError(f"Unknown mesh variant: {variant!r}") from exc

    lines = ["MFEM mesh v1.0", "dimension", "2", "elements", str(len(spec["elements"]))]
    for attribute, connectivity in spec["elements"]:
        lines.append(
            f"{attribute} {QUADRILATERAL_GEOMETRY} "
            + " ".join(str(index) for index in connectivity)
        )

    lines.extend(("boundary", str(len(BOUNDARY_SEGMENTS))))
    for attribute, connectivity in BOUNDARY_SEGMENTS:
        lines.append(
            f"{attribute} {SEGMENT_GEOMETRY} "
            + " ".join(str(index) for index in connectivity)
        )

    lines.extend(("vertices", str(len(BASE_VERTICES)), "2"))
    for x_coord, y_coord in BASE_VERTICES:
        lines.append(f"{x_coord:g} {y_coord:g}")

    return "\n".join(lines) + "\n"


def _section_lines(lines: list[str], name: str) -> list[str]:
    try:
        start = lines.index(name) + 1
    except ValueError as exc:
        raise MeshOrientationError(f"Missing MFEM mesh section: {name}") from exc
    result: list[str] = []
    for line in lines[start:]:
        if line in {"dimension", "elements", "boundary", "vertices"}:
            break
        result.append(line)
    return result


def parse_mesh_text(text: str) -> MeshTopology:
    raw_lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not raw_lines or raw_lines[0] != "MFEM mesh v1.0":
        raise MeshOrientationError("Input is not an MFEM v1.0 mesh")
    if "dimension" not in raw_lines:
        raise MeshOrientationError("MFEM mesh is missing dimension")

    dimension_index = raw_lines.index("dimension") + 1
    try:
        dimension = int(raw_lines[dimension_index])
    except (ValueError, IndexError) as exc:
        raise MeshOrientationError("Invalid MFEM mesh dimension") from exc
    if dimension != 2:
        raise MeshOrientationError("This audit supports the serial two-dimensional H(div) sample")

    element_section = _section_lines(raw_lines, "elements")
    if not element_section:
        raise MeshOrientationError("MFEM mesh has no elements")
    element_count = int(element_section[0])
    elements: list[tuple[int, tuple[int, ...]]] = []
    for line in element_section[1 : element_count + 1]:
        parts = line.split()
        if len(parts) < 3:
            raise MeshOrientationError(f"Invalid element record: {line!r}")
        attribute = int(parts[0])
        geometry = int(parts[1])
        connectivity = tuple(int(value) for value in parts[2:])
        if geometry != QUADRILATERAL_GEOMETRY or len(connectivity) != 4:
            raise MeshOrientationError("This audit requires four-vertex quadrilateral elements")
        elements.append((attribute, connectivity))

    boundary_section = _section_lines(raw_lines, "boundary")
    boundary: list[tuple[int, tuple[int, ...]]] = []
    if boundary_section:
        boundary_count = int(boundary_section[0])
        for line in boundary_section[1 : boundary_count + 1]:
            parts = line.split()
            if len(parts) < 3:
                raise MeshOrientationError(f"Invalid boundary record: {line!r}")
            attribute = int(parts[0])
            geometry = int(parts[1])
            connectivity = tuple(int(value) for value in parts[2:])
            if geometry != SEGMENT_GEOMETRY or len(connectivity) != 2:
                raise MeshOrientationError("This audit requires two-vertex boundary segments")
            boundary.append((attribute, connectivity))

    vertex_section = _section_lines(raw_lines, "vertices")
    if not vertex_section:
        raise MeshOrientationError("MFEM mesh has no vertices")
    vertex_count = int(vertex_section[0])
    spatial_dimension = int(vertex_section[1])
    if spatial_dimension != 2:
        raise MeshOrientationError("The sample mesh must use two-dimensional coordinates")
    vertices: list[tuple[float, float]] = []
    for line in vertex_section[2 : 2 + vertex_count]:
        parts = line.split()
        if len(parts) < 2:
            raise MeshOrientationError(f"Invalid vertex record: {line!r}")
        vertices.append((float(parts[0]), float(parts[1])))

    topology = MeshTopology(
        variant="parsed",
        text=text,
        vertices=tuple(vertices),
        elements=tuple(elements),
        boundary=tuple(boundary),
        orientation={},
    )
    topology = MeshTopology(
        variant="parsed",
        text=text,
        vertices=tuple(vertices),
        elements=tuple(elements),
        boundary=tuple(boundary),
        orientation=validate_topology(topology, allow_reversed=True),
    )
    return topology


def signed_quad_area(vertices: tuple[tuple[float, float], ...], connectivity: tuple[int, ...]) -> float:
    signed_sum = 0.0
    for position, vertex_index in enumerate(connectivity):
        next_index = connectivity[(position + 1) % len(connectivity)]
        x_current, y_current = vertices[vertex_index]
        x_next, y_next = vertices[next_index]
        signed_sum += x_current * y_next - y_current * x_next
    return 0.5 * signed_sum


def validate_topology(topology: MeshTopology, *, allow_reversed: bool = True) -> dict[str, Any]:
    issues: list[str] = []
    signed_areas: list[float] = []
    negative_count = 0
    edge_incidence: dict[tuple[int, int], list[tuple[int, int]]] = {}

    for element_index, (_, connectivity) in enumerate(topology.elements):
        if len(set(connectivity)) != len(connectivity):
            issues.append(f"element {element_index} repeats a vertex: {connectivity}")
        for vertex_index in connectivity:
            if not 0 <= vertex_index < len(topology.vertices):
                issues.append(f"element {element_index} references unknown vertex {vertex_index}")

        area = signed_quad_area(topology.vertices, connectivity)
        signed_areas.append(area)
        if abs(area) < 1.0e-12:
            issues.append(f"element {element_index} has zero signed area")
        elif area < 0.0:
            negative_count += 1

        for local_face, (first_local, second_local) in enumerate(QUAD_EDGE_LOCAL_PAIRS):
            first_vertex = connectivity[first_local]
            second_vertex = connectivity[second_local]
            key = tuple(sorted((first_vertex, second_vertex)))
            edge_incidence.setdefault(key, []).append((element_index, local_face))

    for boundary_index, (_, connectivity) in enumerate(topology.boundary):
        key = tuple(sorted(connectivity))
        if key not in edge_incidence:
            issues.append(f"boundary segment {boundary_index} is not an element edge: {connectivity}")

    for edge_key, incidence in edge_incidence.items():
        if len(incidence) > 2:
            issues.append(f"edge {edge_key} is incident to {len(incidence)} elements")

    if issues:
        status = "invalid"
        valid = False
    elif negative_count and not allow_reversed:
        status = "invalid"
        valid = False
        issues.append(f"{negative_count} element(s) have reversed orientation and reversal is not allowed")
    elif negative_count:
        status = "mixed_reversible"
        valid = True
    else:
        status = "regular"
        valid = True

    return {
        "valid": valid,
        "status": status,
        "issues": issues,
        "negative_element_count": negative_count,
        "signed_areas": signed_areas,
        "edge_count": len(edge_incidence),
        "allow_reversed": allow_reversed,
    }


def load_named_topology(variant: str) -> MeshTopology:
    text = render_mesh_text(variant)
    topology = parse_mesh_text(text)
    orientation = validate_topology(
        topology,
        allow_reversed=variant != "illegal_repeated",
    )
    if not orientation["valid"]:
        raise MeshOrientationError(
            f"Mesh variant {variant!r} has invalid orientation: " + "; ".join(orientation["issues"])
        )
    object.__setattr__(topology, "variant", variant)
    object.__setattr__(topology, "orientation", orientation)
    return topology


def write_mesh_file(variant: str, output_directory: str | Path) -> Path:
    directory = Path(output_directory) / "meshes"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{variant}.mesh"
    path.write_text(render_mesh_text(variant), encoding="utf-8")
    return path


def physical_face_key(vertex_coordinates: list[list[float]]) -> dict[str, Any]:
    rounded = [[round(float(coordinate), 10) for coordinate in point] for point in vertex_coordinates]
    ordered = sorted(rounded, key=lambda point: (point[0], point[1]))
    midpoint = [
        round(sum(point[axis] for point in rounded) / len(rounded), 10)
        for axis in range(2)
    ]
    length = math.hypot(
        rounded[1][0] - rounded[0][0],
        rounded[1][1] - rounded[0][1],
    )
    return {
        "kind": "segment-2d",
        "endpoint_coordinates": ordered,
        "midpoint": midpoint,
        "length": round(length, 12),
    }


def default_output_directory() -> Path:
    return Path(__file__).resolve().parent / "results"


def write_standard_meshes(directory: str | Path | None = None) -> list[Path]:
    target = Path(directory) if directory is not None else Path(__file__).resolve().parent / "meshes"
    return [write_mesh_file(variant, target.parent if target.name == "meshes" else target)
            for variant in VARIANTS]


if __name__ == "__main__":
    for mesh_path in write_standard_meshes():
        topology = parse_mesh_text(mesh_path.read_text(encoding="utf-8"))
        print(mesh_path, topology.orientation["status"], topology.orientation["negative_element_count"])
