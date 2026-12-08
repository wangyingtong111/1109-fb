"""Unit tests for the per-process Linux mount tree interpretation.

No memory image is required: the small surface consumed by the mount view
engine (mount parent/mountpoint links and dentry directory listings) is built
from lightweight in-memory objects. This mirrors the mocking style already used
by the other framework-only Linux tests.
"""

from types import SimpleNamespace

import pytest

from volatility3.plugins.linux.mounttree import view


def _dentry(name, children=None, address=None, parent=None):
    """A dentry-like object exposing only what the engine touches."""
    children = list(children or [])
    dentry = SimpleNamespace(
        d_name=SimpleNamespace(name_as_str=lambda name=name: name),
        _children=children,
        d_parent=parent,
        is_readable=lambda: True,
    )
    dentry.get_subdirs = lambda dentry=dentry: iter(dentry._children)
    if address is not None:
        dentry.vol = SimpleNamespace(offset=address)
    return dentry


def _mount(
    mnt_id,
    address,
    parent,
    root_dentry,
    mountpoint_dentry,
    parent_addr=None,
):
    """A mount-like object exposing the extension methods used by the engine."""
    parent_addr = parent_addr if parent_addr is not None else address
    mount = SimpleNamespace(
        mnt_id=mnt_id,
        root_dentry=root_dentry,
        mountpoint_dentry=mountpoint_dentry,
        parent=parent,
        parent_addr=parent_addr,
    )
    mount.vol = SimpleNamespace(offset=address)
    mount.get_mnt_parent = lambda mount=mount: mount.parent
    mount.get_dentry_current = lambda mount=mount: mount.root_dentry
    mount.get_mnt_mountpoint = lambda mount=mount: mount.mountpoint_dentry
    return mount


def _namespace(mounts):
    namespace = SimpleNamespace(is_readable=lambda: True)
    namespace.vol = SimpleNamespace(offset=0x4000)
    namespace.get_mount_points = lambda mounts=mounts: list(mounts)
    return namespace


def _two_process_view():
    """Builds the shared-namespace scenario from the task description.

    Layout as observed from the common root::

        /                  mnt 1 (root, rootfs)
        /data              mnt 2 (disk mounted on /data)
        /data/inner        mnt 5 (view-private nested mount)
        /srv/bind          mnt 3 (bind of /data, mnt_parent -> mnt 1)
        /srv/bind/inner    mnt 4 (nested mount visible through the bind)

    The path /srv/bind/inner crosses two mount boundaries (the bind and the
    nested mount) and is the acceptance path required by the specification.
    """
    root_d = _dentry("/", address=0xD001)
    srv_d = _dentry("srv", address=0xD002, parent=root_d)
    bind_dir_d = _dentry("bind", address=0xD003, parent=srv_d)
    data_dir_d = _dentry("data", address=0xD004, parent=root_d)
    inner_dir_on_rootfs = _dentry(
        "inner", address=0xD005, parent=data_dir_d
    )

    data_fs_root = _dentry("/", address=0xD101)
    data_inner_mp = _dentry("inner", address=0xD102, parent=data_fs_root)
    data_report = _dentry(
        "report.txt", address=0xD103, parent=data_fs_root
    )

    inner_fs_root = _dentry("/", address=0xD201)
    inner_marker = _dentry(
        "marker", address=0xD202, parent=inner_fs_root
    )
    inner_fs_root._children = [inner_marker]

    bind_fs_root = data_fs_root
    bind_inner_mp = data_inner_mp

    # Root filesystem dentries: /srv/bind and /data (mount point dirs), plus
    # the plain inner directory used when no mount covered /data yet.
    root_d._children = [srv_d, data_dir_d]
    srv_d._children = [bind_dir_d]
    data_dir_d._children = [inner_dir_on_rootfs]

    # The data filesystem contains the inner mount point and a regular entry.
    data_fs_root._children = [data_inner_mp, data_report]

    mounts = {}
    mounts[1] = _mount(1, 0x1001, None, root_d, root_d, parent_addr=0x1001)
    mounts[2] = _mount(
        2, 0x1002, mounts[1], data_fs_root, data_dir_d, parent_addr=0x1001
    )
    mounts[5] = _mount(
        5, 0x1005, mounts[2], inner_fs_root, data_inner_mp, parent_addr=0x1002
    )
    mounts[3] = _mount(
        3, 0x1003, mounts[1], bind_fs_root, bind_dir_d, parent_addr=0x1001
    )
    mounts[4] = _mount(
        4, 0x1004, mounts[3], inner_fs_root, bind_inner_mp, parent_addr=0x1003
    )

    namespace = _namespace(list(mounts.values()))
    mount_view = view.MountView(namespace, namespace.get_mount_points())
    return mount_view, mounts


def test_view_tree_structure_and_roots():
    mount_view, mounts = _two_process_view()

    assert [node.mnt_id for node in mount_view.roots] == [1]
    root = mount_view.get_node(1)
    assert root.is_root
    assert root.display_path == "/"
    assert root.known_ancestor_ids == ()

    child_ids = {node.mnt_id for node in root.children}
    assert child_ids == {2, 3}

    bind_node = mount_view.get_node(3)
    assert bind_node.display_path == "/srv/bind"
    assert bind_node.known_ancestor_ids == (1,)

    nested = mount_view.get_node(4)
    assert nested.display_path == "/srv/bind/inner"
    assert nested.known_ancestor_ids == (1, 3)


def test_resolve_crosses_bind_and_nested_boundaries():
    mount_view, _mounts = _two_process_view()

    through_bind = mount_view.resolve("/srv/bind/inner")
    assert through_bind.complete
    assert through_bind.fully_visible
    assert through_bind.mount_id == 4
    assert through_bind.display_path == "/srv/bind/inner"
    assert through_bind.relative_path == ()
    assert through_bind.known_ancestor_ids == (1, 3)

    # The same logical nested filesystem reached through the other mount path
    # must land on the sibling mount mnt 5, proving the resolution is view
    # dependent rather than keyed on a flat mount name.
    through_data = mount_view.resolve("/data/inner")
    assert through_data.complete
    assert through_data.mount_id == 5
    assert through_data.display_path == "/data/inner"
    assert through_data.known_ancestor_ids == (1, 2)


def test_resolve_reports_components_below_mount_root():
    mount_view, _mounts = _two_process_view()

    report = mount_view.resolve("/data/report.txt")
    assert report.complete
    assert report.mount_id == 2
    assert report.relative_path == ("report.txt",)

    marker = mount_view.resolve("/srv/bind/inner/marker")
    assert marker.complete
    assert marker.mount_id == 4
    assert marker.relative_path == ("marker",)


def test_missing_component_does_not_fake_full_visibility():
    mount_view, _mounts = _two_process_view()

    result = mount_view.resolve("/data/does-not-exist/nope")
    assert not result.complete
    assert result.fully_visible
    assert result.missing_component == "does-not-exist"
    assert result.resolved_components == 1
    assert result.mount_id == 2


def test_trimmed_parent_is_distinct_from_real_root_but_siblings_survive():
    mount_view, mounts = _two_process_view()

    # Simulate trimming the sample: drop mnt 1 (the root) and mnt 2 while
    # keeping the bind subtree mnt 3 -> mnt 4 intact.
    surviving = [mounts[3], mounts[4], mounts[5]]
    # mnt 5 still points at the now-missing mnt 2.
    trimmed_namespace = _namespace(surviving)
    trimmed = view.MountView(
        trimmed_namespace, trimmed_namespace.get_mount_points()
    )

    root_ids = {node.mnt_id for node in trimmed.roots}
    assert root_ids == {3, 5}

    detached_parent = trimmed.get_node(3)
    detached_nested = trimmed.get_node(5)
    assert detached_parent.parent_missing
    assert not detached_parent.is_root
    assert detached_nested.parent_missing

    # Detached nodes must never look like the genuine root.
    assert detached_parent.display_path.startswith(view.UNKNOWN_PARENT_PREFIX)
    assert detached_parent.display_path != "/"
    assert detached_parent.known_ancestor_ids == ()

    # The confirmed parent/child relationship between mnt 3 and mnt 4 stays
    # fully readable even though the outer parent vanished.
    kept_child = trimmed.get_node(4)
    assert [node.mnt_id for node in detached_parent.children] == [4]
    assert kept_child.known_ancestor_ids == (3,)
    assert (
        kept_child.display_path
        == f"{view.UNKNOWN_PARENT_PREFIX}/srv/bind/inner"
    )

    # A resolution starting inside the detached subtree cannot claim the chain
    # was visible from the real root.
    result = trimmed.resolve("/inner/marker")
    assert result.mount_id == 4
    assert not result.fully_visible
    assert result.known_ancestor_ids == (3,)


def test_provider_shares_one_view_per_namespace():
    _mount_view, mounts = _two_process_view()
    namespace = _namespace(list(mounts.values()))

    provider = view.MountViewProvider()
    first = provider.get_view(namespace)
    second = provider.get_view(namespace)
    assert first is second
    assert len(provider) == 1

    # A distinct namespace object gets its own cached view.
    other_namespace = _namespace(list(mounts.values()))
    other_namespace.vol = SimpleNamespace(offset=0x4001)
    other = provider.get_view(other_namespace)
    assert other is not first
    assert len(provider) == 2


def test_repeated_lookups_scale_with_depth_not_total_mounts():
    mount_view, _mounts = _two_process_view()

    # Spy on the dentry child enumeration: each component resolution may only
    # touch the current directory, never the whole tree.
    calls = []
    original = view._child_dentries

    def counting(dentry):
        calls.append(dentry)
        return original(dentry)

    view._child_dentries = counting
    try:
        for _ in range(10):
            result = mount_view.resolve("/srv/bind/inner/marker")
            assert result.complete
    finally:
        view._child_dentries = original

    # One directory listing per visible hierarchy level (the four levels
    # "srv" -> bind mount -> inner mount -> "marker"), repeated for every
    # request. Work therefore scales with path depth and request count, never
    # with the total number of mounts in the namespace.
    assert len(calls) == 10 * 4
    assert all(call is not None for call in calls)


def test_split_path_normalization():
    assert view._split_path("/a/b/c/") == ["a", "b", "c"]
    assert view._split_path("/") == []
    assert view._split_path("//a//b") == ["a", "b"]


def test_resolve_without_any_mount_raises():
    empty_namespace = _namespace([])
    empty_view = view.MountView(empty_namespace, [])

    with pytest.raises(Exception):
        empty_view.resolve("/anything")


def test_broken_dentry_chain_does_not_fabricate_root_path():
    # A mount whose mountpoint dentry has no usable parent link mimics a
    # partially overwritten sample: the name is known but the route back to
    # the mount root is not.
    orphan_mp = _dentry("stray", address=0xD901)
    orphan_mp.d_parent = None
    orphan_root = _dentry("/", address=0xD902)

    orphan_mount = _mount(
        9, 0x1009, None, orphan_root, orphan_mp, parent_addr=0x1009
    )
    namespace = _namespace([orphan_mount])
    orphan_view = view.MountView(namespace, [orphan_mount])

    node = orphan_view.get_node(9)
    assert node.is_root
    # A genuine root still displays "/" regardless of the broken chain.
    assert node.display_path == "/"


def test_child_with_broken_dentry_chain_is_marked_unresolved():
    root_d = _dentry("/", address=0xDE01)
    broken_mp = _dentry("ghost", address=0xDE02, parent=root_d)
    # Sever the parent chain after construction to simulate a missing dentry.
    broken_mp.d_parent = None
    child_root = _dentry("/", address=0xDE03)

    root_mount = _mount(1, 0x1F01, None, root_d, root_d, parent_addr=0x1F01)
    child_mount = _mount(
        2,
        0x1F02,
        root_mount,
        child_root,
        broken_mp,
        parent_addr=0x1F01,
    )
    namespace = _namespace([root_mount, child_mount])
    broken_view = view.MountView(
        namespace, [root_mount, child_mount]
    )

    child = broken_view.get_node(2)
    assert child.display_path.startswith(view.UNKNOWN_PARENT_PREFIX)
    assert child.display_path != "/ghost"


@pytest.mark.parametrize(
    "requested,expected_mnt",
    [
        ("/", 1),
        ("/data", 2),
        ("/srv/bind", 3),
    ],
)
def test_mount_point_directory_resolves_to_topmost_mount(requested, expected_mnt):
    mount_view, _mounts = _two_process_view()
    result = mount_view.resolve(requested)
    assert result.complete
    assert result.mount_id == expected_mnt

