# This file is Copyright 2026 Volatility Foundation and licensed under the Volatility Software License 1.0
# which is available at https://www.volatilityfoundation.org/license/vsl-v1.0
#
"""Mount tree interpreted from a particular process observation point.

The engine is deliberately split from the rendering plugin so that it can be
exercised without a full memory image and reused as a library.  It only relies
on the small surface already exposed by the ``mount``/``vfsmount`` and
``dentry`` symbol extensions, which keeps it usable across every kernel the
framework supports and trivially mockable in unit tests.
"""

import dataclasses
from typing import Dict, Iterable, List, Optional, Tuple

from volatility3.framework import exceptions, interfaces

# Prefix used for a mount whose parent link is known to be unreachable in the
# current sample. It is intentionally different from the single "/" used by a
# genuine namespace root so the two cases can never be confused in the output.
UNKNOWN_PARENT_PREFIX = "<unresolved-parent>"


@dataclasses.dataclass
class MountNode:
    """A single mount as seen inside a :class:`MountView`.

    Attributes:
        mnt_id: Kernel mount identifier (``mnt_id``).
        mount: The underlying kernel ``mount``/``vfsmount`` object.
        parent_id: Identifier of the mount this one is stacked on, if known.
        root_dentry: Root dentry of this mounted filesystem.
        mountpoint_dentry: Dentry of the directory this mount covers in its
            parent mount.
        children: Direct child mounts, kept in discovery order.
        is_root: This mount is a real root of the observable tree.
        parent_missing: The parent mount referenced by the kernel is not part
            of the observable view (typically because that part of the sample
            was trimmed), so ancestry cannot be traced beyond this node.
        display_path: Best displayable path of the mount point within the
            view. It is only fully qualified when every ancestor is known.
        known_ancestor_ids: Mount ids from which this node is provably
            reachable inside the view. Empty for a detached subtree.
    """

    mnt_id: int
    mount: object
    parent_id: Optional[int]
    root_dentry: object
    mountpoint_dentry: object
    children: List["MountNode"] = dataclasses.field(default_factory=list)
    is_root: bool = False
    parent_missing: bool = False
    display_path: str = UNKNOWN_PARENT_PREFIX
    known_ancestor_ids: Tuple[int, ...] = dataclasses.field(default_factory=tuple)


@dataclasses.dataclass
class PathResolution:
    """Result of interpreting an absolute path inside a :class:`MountView`.

    Attributes:
        requested_path: The path as requested, normalized for display.
        mount: The :class:`MountNode` the path finally lands on.
        relative_path: Path components below the mount root that were
            traversed. An empty tuple means the mount root itself.
        display_path: Displayable path of the terminal mount in this view.
        complete: Every component, including the terminal dentry, was found.
        fully_visible: The whole chain from the process root was traversed,
            i.e. the answer is guaranteed to start at the actual root.
        resolved_components: Number of path components that were confirmed.
        missing_component: First component that could not be located, if any.
        known_ancestor_ids: Ancestor range the current evidence supports.
    """

    requested_path: str
    mount: MountNode
    relative_path: Tuple[str, ...]
    display_path: str
    complete: bool
    fully_visible: bool
    resolved_components: int
    missing_component: Optional[str]
    known_ancestor_ids: Tuple[int, ...]

    @property
    def mount_id(self) -> int:
        return self.mount.mnt_id

    @property
    def parent_missing(self) -> bool:
        return self.mount.parent_missing


def _split_path(path: str) -> List[str]:
    """Normalizes an absolute path into its non-empty components."""
    return [component for component in path.split("/") if component]


def _dentry_name(dentry) -> Optional[str]:
    """Returns the on-disk name of a dentry, tolerating unreadable names."""
    name = dentry.d_name.name_as_str()
    if name is None:
        return None
    return name.strip("/")


def _child_dentries(dentry) -> Iterable:
    """Yields the directory entry children of ``dentry``.

    Subdirectory dentries are all that matter for path resolution; regular
    files are never a mount point nor traversed by an absolute directory walk.
    """
    for child in dentry.get_subdirs():
        if child and child.is_readable():
            yield child


class MountView:
    """Mount tree observed from one mount namespace.

    The tree is constructed once and every subsequent lookup is proportional
    to the number of visible hierarchy levels and the number of requested
    paths, never to the total amount of mounts in the system.

    Mounts are identified by their kernel address, while mount ids are kept
    for reporting. Parent links whose target is absent from the namespace are
    preserved as detached subtrees instead of being silently reattached to the
    root, which keeps sibling relationships readable without inventing
    ancestry.
    """

    def __init__(self, namespace, mounts: Iterable, task=None) -> None:
        self._nodes_by_addr: Dict[int, MountNode] = {}
        self._nodes_by_id: Dict[int, MountNode] = {}
        self._roots: List[MountNode] = []
        # Kept for callers that want to correlate a view back to the kernel
        # namespace object it was derived from; not needed for construction.
        self.namespace = namespace
        self.reference_task = task
        self._build(mounts)

    def _build(self, mounts: Iterable) -> None:
        raw_mounts = list(mounts)
        addressed: Dict[int, object] = {}
        for mount in raw_mounts:
            addressed[int(mount.vol.offset)] = mount

        for mount in raw_mounts:
            node = self._make_node(mount)
            self._nodes_by_addr[int(mount.vol.offset)] = node
            self._nodes_by_id[node.mnt_id] = node

        for addr, node in self._nodes_by_addr.items():
            parent_mount = node.mount.get_mnt_parent()
            parent_addr = int(parent_mount.vol.offset) if parent_mount else 0
            if parent_addr and parent_addr != addr and parent_addr in addressed:
                self._nodes_by_addr[parent_addr].children.append(node)
            elif parent_addr and parent_addr != addr:
                # The kernel references a parent that is not observable in
                # this sample. Keep the subtree, but do not pretend it hangs
                # off the real root.
                node.parent_missing = True
                self._roots.append(node)
            else:
                # A self-referential (or absent) parent link is how the kernel
                # marks an actual tree root.
                node.is_root = True
                self._roots.append(node)

        for root in self._roots:
            self._annotate(root, ancestors=())

    def _make_node(self, mount) -> MountNode:
        root_dentry = mount.get_dentry_current()
        mountpoint = mount.get_mnt_mountpoint()
        parent = mount.get_mnt_parent()
        parent_id = None
        if parent and int(parent.vol.offset) != int(mount.vol.offset):
            with _swallow_invalid():
                parent_id = int(parent.mnt_id)
        return MountNode(
            mnt_id=int(mount.mnt_id),
            mount=mount,
            parent_id=parent_id,
            root_dentry=root_dentry,
            mountpoint_dentry=mountpoint,
        )

    def _annotate(self, node: MountNode, ancestors: Tuple[int, ...]) -> None:
        if node.is_root:
            node.display_path = "/"
            node.known_ancestor_ids = ()
        elif node.parent_missing:
            node.display_path = self._detached_display(node)
            node.known_ancestor_ids = ()
        else:
            parent_node = self._nodes_by_addr[
                int(node.mount.get_mnt_parent().vol.offset)
            ]
            node.display_path = self._path_inside_parent(node, parent_node)
            node.known_ancestor_ids = ancestors

        child_ancestors = ancestors + (node.mnt_id,)
        for child in node.children:
            self._annotate(child, child_ancestors)

    def _path_inside_parent(
        self, node: MountNode, parent_node: MountNode
    ) -> str:
        """Builds the view path of a mount point.

        Mirrors the kernel ``prepend_path`` walk: climb the dentry parent chain
        inside the parent mount until reaching that mount's root dentry,
        crossing into the parent mount's own path prefix when a mount boundary
        is hit. This captures plain intermediate directories (for example
        ``/srv`` in ``/srv/bind``) that are not themselves mount points.
        """
        components: List[str] = []
        dentry = node.mountpoint_dentry
        current_parent = parent_node
        seen = set()
        while dentry is not None and id(dentry) not in seen:
            seen.add(id(dentry))
            if dentry == current_parent.root_dentry:
                base = current_parent.display_path
                if not components:
                    return base
                suffix = "/".join(reversed(components))
                return "/" + suffix if base == "/" else f"{base}/{suffix}"

            name = _dentry_name(dentry)
            if name:
                components.append(name)
            dentry = getattr(dentry, "d_parent", None)

        # The dentry chain could not be traced back to a known mount root, for
        # instance because an intermediate dentry is unreadable in the sample.
        suffix = "/".join(reversed(components))
        return f"{UNKNOWN_PARENT_PREFIX}/{suffix}" if suffix else UNKNOWN_PARENT_PREFIX

    @staticmethod
    def _detached_display(node: MountNode) -> str:
        # Reuse the generic chain walk against whatever parent information is
        # still observable; the node is detached so the result is prefixed.
        components: List[str] = []
        dentry = node.mountpoint_dentry
        seen = set()
        while dentry is not None and id(dentry) not in seen:
            seen.add(id(dentry))
            name = _dentry_name(dentry)
            if name and name != "/":
                components.append(name)
            dentry = getattr(dentry, "d_parent", None)
            if dentry is None or getattr(dentry, "is_root", lambda: False)():
                break
        if not components:
            return UNKNOWN_PARENT_PREFIX
        return f"{UNKNOWN_PARENT_PREFIX}/" + "/".join(reversed(components))

    @property
    def roots(self) -> Tuple[MountNode, ...]:
        return tuple(self._roots)

    @property
    def nodes(self) -> Tuple[MountNode, ...]:
        return tuple(self._nodes_by_id.values())

    def get_node(self, mnt_id: int) -> Optional[MountNode]:
        return self._nodes_by_id.get(mnt_id)

    def walk_tree(self) -> Iterable[Tuple[int, MountNode]]:
        """Yields ``(depth, node)`` pairs in pre-order for tree rendering."""

        def descend(node: MountNode, depth: int):
            yield depth, node
            for child in node.children:
                yield from descend(child, depth + 1)

        for root in self._roots:
            yield from descend(root, 0)

    def _follow_mount(
        self, dentry, current: MountNode
    ) -> Tuple[MountNode, object]:
        """Crosses every mount stacked on top of ``dentry`` (kernel
        ``follow_mount``/``__lookup_mnt`` behavior).

        Returns the topmost mount together with its root dentry.
        """
        seen = set()
        while True:
            stacked = self._mount_on(current, dentry)
            if stacked is None or stacked.mnt_id in seen:
                return current, dentry
            seen.add(stacked.mnt_id)
            current = stacked
            dentry = current.root_dentry

    def _mount_on(self, parent: MountNode, dentry) -> Optional[MountNode]:
        for child in parent.children:
            if child.mountpoint_dentry == dentry:
                return child
        return None

    def _find_child_dentry(self, dentry, name: str):
        for child in _child_dentries(dentry):
            if _dentry_name(child) == name:
                return child
        return None

    def resolve(self, path: str) -> PathResolution:
        """Interprets an absolute path as a process in this view would.

        Resolution starts at the process-visible root mount and descends one
        component at a time. Each mount boundary is crossed before the next
        component is examined. If a component cannot be located the walk stops
        and the result reports exactly how far the evidence reaches instead of
        claiming the full root-to-leaf chain was visible.
        """
        components = _split_path(path)
        if not self._roots:
            raise exceptions.VolatilityException(
                "Cannot resolve paths: the mount namespace contains no "
                "observable mounts"
            )
        entry_root = self._entry_root()
        current = entry_root
        # Invariant for the whole walk: ``dentry`` always belongs to
        # ``current`` and ``relative`` holds the confirmed components below
        # its root dentry. Crossing a mount resets both.
        dentry = current.root_dentry
        relative: List[str] = []
        fully_visible = entry_root.is_root

        for index, component in enumerate(components):
            # A mount may cover the directory we are standing on; the kernel
            # always resolves through the topmost mount before looking up the
            # next component. After crossing, dentry is the new mount root.
            current, dentry = self._follow_mount(dentry, current)

            next_dentry = self._find_child_dentry(dentry, component)
            if next_dentry is None:
                return PathResolution(
                    requested_path=path,
                    mount=current,
                    relative_path=tuple(relative),
                    display_path=current.display_path,
                    complete=False,
                    fully_visible=fully_visible,
                    resolved_components=index,
                    missing_component=component,
                    known_ancestor_ids=current.known_ancestor_ids,
                )

            dentry = next_dentry
            relative.append(component)

            # The freshly looked-up directory might itself be a mount point.
            crossed, crossed_dentry = self._follow_mount(dentry, current)
            if crossed is not current:
                current, dentry = crossed, crossed_dentry
                relative = []
                if current.parent_missing:
                    fully_visible = False

        # Handle a terminal mount on the final directory itself.
        current, dentry = self._follow_mount(dentry, current)
        if current.parent_missing:
            fully_visible = False

        return PathResolution(
            requested_path=path,
            mount=current,
            relative_path=tuple(relative),
            display_path=current.display_path,
            complete=True,
            fully_visible=fully_visible,
            resolved_components=len(components),
            missing_component=None,
            known_ancestor_ids=current.known_ancestor_ids,
        )

    def _entry_root(self) -> MountNode:
        """Selects the mount a process lands on when resolving ``/``.

        A genuine namespace root always wins. If the sample only contains
        detached subtrees the first detached root is used as the entry point
        and every answer is marked as not fully visible.
        """
        for root in self._roots:
            if root.is_root:
                return root
        return self._roots[0]


class _swallow_invalid:
    """Context manager turning unreadable kernel memory into ``None``.

    Tree construction must survive a single smeared pointer (for example an
    unreadable parent id) without discarding the whole mount, while genuine
    programming errors still propagate.
    """

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            return False
        return issubclass(
            exc_type,
            (
                exceptions.InvalidAddressException,
                AttributeError,
                ValueError,
            ),
        )


class MountViewProvider:
    """Builds and caches :class:`MountView` objects for a single analysis.

    Views are keyed by mount namespace, so every process sharing a namespace
    reuses the exact same tree. A full report over N processes therefore holds
    one intermediate tree per distinct namespace rather than one per process.
    """

    def __init__(self) -> None:
        self._views: Dict[int, MountView] = {}

    def get_view(
        self,
        namespace,
        task: Optional[interfaces.objects.ObjectInterface] = None,
    ) -> MountView:
        key = self._namespace_key(namespace)
        view = self._views.get(key)
        if view is None:
            view = MountView(namespace, namespace.get_mount_points(), task=task)
            self._views[key] = view
        return view

    @staticmethod
    def _namespace_key(namespace) -> int:
        return int(namespace.vol.offset)

    def __len__(self) -> int:
        return len(self._views)
