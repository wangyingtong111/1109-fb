"""Mirror-tree reads with replayable, evidence-growing observations.

The semantics here mirror the Coq development in ``coq/MirrorRead.v``:

* a read returns ``Some(value)`` / ``None`` instead of a bare value, so a
  genuine sample equal to ``0`` is never confused with a missing sample;
* reading the mirrored tree along ``p`` equals reading the original along
  the reversed-direction route, for every finite tree and every route.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterator, List, Optional, Sequence, Tuple

__all__ = [
    "Direction",
    "LEFT",
    "RIGHT",
    "Tree",
    "Leaf",
    "Node",
    "Step",
    "Replay",
    "Candidate",
    "Diagnosis",
    "flip",
    "reverse_route",
    "mirror",
    "lookup",
    "replay",
    "check_correspondence",
    "diagnose",
]


class Direction(Enum):
    """Which branch to take at a node."""

    LEFT = "L"
    RIGHT = "R"

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


LEFT = Direction.LEFT
RIGHT = Direction.RIGHT


class Tree:
    """Marker base class; build trees with :class:`Leaf` and :class:`Node`."""

    __slots__ = ()


@dataclass(frozen=True)
class Leaf(Tree):
    value: object


@dataclass(frozen=True)
class Node(Tree):
    left: Tree
    right: Tree


def flip(direction: Direction) -> Direction:
    """Swap left and right."""
    return RIGHT if direction is LEFT else LEFT


def reverse_route(route: Sequence[Direction]) -> List[Direction]:
    """Flip every direction; this is the mirrored route."""
    return [flip(d) for d in route]


def mirror(tree: Tree) -> Tree:
    """Swap the two subtrees of every node."""
    if isinstance(tree, Leaf):
        return Leaf(tree.value)
    return Node(mirror(tree.right), mirror(tree.left))


def lookup(tree: Tree, route: Sequence[Direction]) -> Optional[object]:
    """Follow ``route`` and return the sample, or ``None`` if it cannot."""
    node = tree
    for direction in route:
        if isinstance(node, Leaf):
            return None  # asked to keep going past a leaf
        node = node.left if direction is LEFT else node.right
    if isinstance(node, Leaf):
        return node.value
    return None  # the route stopped at an internal node


@dataclass(frozen=True)
class Step:
    """One visited edge of a replay.

    ``depth`` counts edges already followed; ``position`` is the route prefix
    consumed so far; ``target`` identifies which tree/route pair the walk
    belongs to (e.g. ``"original"`` or ``"mirror"``).
    """

    depth: int
    target: str
    position: Tuple[Direction, ...]
    branch: Direction
    subtree: Tree
    note: str


@dataclass(frozen=True)
class Replay:
    """The full result of walking one route against one tree."""

    target: str
    route: Tuple[Direction, ...]
    steps: Tuple[Step, ...]
    result: Optional[object]
    stopped_at: Tree

    def render(self) -> str:
        lines = [f"target={self.target} route={_format_route(self.route)}"]
        for step in self.steps:
            lines.append(
                f"  depth {step.depth}: take {step.branch} "
                f"({step.note}) at {_format_route(step.position)}"
            )
        lines.append(f"  result={_format_result(self.result)}")
        return "\n".join(lines)


def replay(
    tree: Tree,
    route: Sequence[Direction],
    *,
    target: str = "original",
) -> Iterator[Step]:
    """Walk ``route`` lazily, yielding one :class:`Step` per edge visited.

    The generator only touches the branches on the given path: exploring a
    deep route never enumerates reachable or unreachable sibling routes.
    Consume it directly for streaming evidence, or call
    :func:`replay_collected` for a bundled :class:`Replay`.
    """
    node = tree
    position: List[Direction] = []
    for depth, direction in enumerate(route):
        if isinstance(node, Leaf):
            yield Step(
                depth=depth,
                target=target,
                position=tuple(position),
                branch=direction,
                subtree=node,
                note="blocked: already at a leaf",
            )
            return
        subtree = node.left if direction is LEFT else node.right
        yield Step(
            depth=depth,
            target=target,
            position=tuple(position),
            branch=direction,
            subtree=subtree,
            note="left subtree" if direction is LEFT else "right subtree",
        )
        node = subtree
        position.append(direction)


def replay_collected(
    tree: Tree,
    route: Sequence[Direction],
    *,
    target: str = "original",
) -> Replay:
    steps = tuple(replay(tree, route, target=target))
    return Replay(
        target=target,
        route=tuple(route),
        steps=steps,
        result=lookup(tree, route),
        stopped_at=_walk(tree, route),
    )


def _walk(tree: Tree, route: Sequence[Direction]) -> Tree:
    node = tree
    for direction in route:
        if isinstance(node, Leaf):
            return node
        node = node.left if direction is LEFT else node.right
    return node


@dataclass(frozen=True)
class Candidate:
    """One observation to check against the mirror correspondence."""

    name: str
    tree: Tree
    route: Tuple[Direction, ...]
    expected: Optional[object]


def check_correspondence(candidates: Sequence[Candidate]) -> List[str]:
    """Return human-readable failures; an empty list means every check passed.

    A candidate only passes when its own read matches ``expected`` *and* the
    mirrored observation matches at the reversed route.  Unclosed candidates
    are reported individually, never bundled into a blanket success.
    """
    failures: List[str] = []
    for candidate in candidates:
        observed = lookup(candidate.tree, candidate.route)
        mirrored_route = reverse_route(candidate.route)
        mirrored = lookup(mirror(candidate.tree), mirrored_route)
        if observed != candidate.expected:
            failures.append(
                f"{candidate.name}: expected {_format_result(candidate.expected)} "
                f"but read {_format_result(observed)}"
            )
        if mirrored != observed:
            failures.append(
                f"{candidate.name}: mirror mismatch at "
                f"{_format_route(mirrored_route)}: "
                f"{_format_result(mirrored)} != {_format_result(observed)}"
            )
    return failures


@dataclass(frozen=True)
class Diagnosis:
    """Outcome of :func:`diagnose`, including the first divergence point."""

    kind: str
    value: Optional[object]
    depth: int

    def render(self) -> str:
        if self.kind == "found":
            return f"found sample {self.value!r} at depth {self.depth}"
        if self.kind == "past_leaf":
            return (
                f"route continues past leaf holding {self.value!r} "
                f"at depth {self.depth}"
            )
        return f"route stops at an internal node at depth {self.depth}"


def diagnose(tree: Tree, route: Sequence[Direction]) -> Diagnosis:
    """Locate the first position where a route stops matching the tree."""
    node = tree
    for depth, direction in enumerate(route):
        if isinstance(node, Leaf):
            return Diagnosis("past_leaf", node.value, depth)
        node = node.left if direction is LEFT else node.right
    if isinstance(node, Leaf):
        return Diagnosis("found", node.value, len(route))
    return Diagnosis("fell_off_node", None, len(route))


def _format_route(route: Sequence[Direction]) -> str:
    return "[" + "".join(str(d) for d in route) + "]"


def _format_result(value: Optional[object]) -> str:
    return "None" if value is None else f"Some({value!r})"
