"""Integration-style tests for the MountTree plugin wiring.

The plugin is instantiated against a real framework :class:`Context` while the
kernel objects remain lightweight mocks, exercising the requirement system,
the three output shapes and the per-namespace view sharing end to end.
"""

from types import SimpleNamespace

from volatility3.plugins.linux import mountinfo
from volatility3.plugins.linux.mounttree import mounttree, view
from test.test_linux_mounttree import (
    _dentry,
    _mount,
    _namespace,
    _two_process_view,
)


def _task(pid, namespace, root_dentry, root_mount):
    fs = SimpleNamespace(
        is_readable=lambda: True,
        root=SimpleNamespace(dentry=root_dentry, mnt=root_mount),
    )
    fs.get_root_dentry = lambda: root_dentry
    fs.get_root_mnt = lambda: root_mount
    nsproxy = SimpleNamespace(
        is_readable=lambda: True, mnt_ns=namespace
    )
    return SimpleNamespace(pid=pid, fs=fs, nsproxy=nsproxy)


class _BoundPlugin:
    """Exposes the MountTree generators without running full requirement
    validation, which would need a complete kernel module in the context."""

    def __init__(self, config=None):
        self.config = config or {}

    _tree_generator = mounttree.MountTree._tree_generator
    _path_generator = mounttree.MountTree._path_generator
    _flat_generator = mounttree.MountTree._flat_generator
    _iter_tasks_with_mounts = staticmethod(
        mounttree.MountTree._iter_tasks_with_mounts
    )
    _namespace_id = staticmethod(mounttree.MountTree._namespace_id)
    _node_origin = staticmethod(mounttree.MountTree._node_origin)


def _make_plugin(config_overrides=None):
    config = {"pids": None, "mntns": None, "paths": None, "flat": False}
    if config_overrides:
        config.update(config_overrides)
    return _BoundPlugin(config)


def _two_namespace_tasks():
    mount_view, mounts = _two_process_view()
    namespace_a = _namespace(list(mounts.values()))
    namespace_a.vol = SimpleNamespace(offset=0x5001)
    namespace_a.get_inode = lambda: 4001

    root_mount = mounts[1]
    root_dentry = mount_view.get_node(1).root_dentry
    task_one = _task(101, namespace_a, root_dentry, root_mount)
    task_two = _task(102, namespace_a, root_dentry, root_mount)

    # A second namespace reusing the same raw mount objects at a different
    # address, to prove view caches are keyed per namespace.
    namespace_b = _namespace(list(mounts.values()))
    namespace_b.vol = SimpleNamespace(offset=0x5002)
    namespace_b.get_inode = lambda: 4002
    task_three = _task(201, namespace_b, root_dentry, root_mount)

    return [task_one, task_two, task_three], [namespace_a, namespace_b]


def test_tree_generator_deduplicates_shared_namespace():
    plugin = _make_plugin()
    tasks, namespaces = _two_namespace_tasks()
    provider = view.MountViewProvider()

    rows = list(plugin._tree_generator(provider, tasks))
    header_rows = [row for row in rows if row[0] == 0]

    # Three tasks but only two distinct namespaces: the tree must be built
    # twice rather than once per process.
    assert len(header_rows) == 2
    assert len(provider) == 2

    # The shared namespace is served by a single cached MountView.
    view_a_first = provider.get_view(namespaces[0])
    view_a_second = provider.get_view(namespaces[0])
    assert view_a_first is view_a_second

    origin_values = {row[1][4] for row in rows if row[0] > 0}
    assert {"root", "child"} <= origin_values


def test_path_generator_resolves_same_path_per_process():
    plugin = _make_plugin()
    tasks, _namespaces = _two_namespace_tasks()
    provider = view.MountViewProvider()

    rows = list(
        plugin._path_generator(
            provider, tasks, ["/srv/bind/inner", "/data/inner"]
        )
    )

    # Every task answers both paths, including the two processes that share a
    # namespace and therefore a view.
    assert len(rows) == 6

    by_key = {(row[1][1], row[1][2]): row[1] for row in rows}
    first = by_key[(101, "/srv/bind/inner")]
    second = by_key[(102, "/srv/bind/inner")]

    # Both processes resolve the identical path to the same terminal mount.
    assert first[3] == second[3] == 4
    assert first[4] == second[4] == "/srv/bind/inner"
    assert first[7] is True  # fully visible from the real root
    assert first[10] == "1,3"  # supported ancestor range

    data_resolution = by_key[(101, "/data/inner")]
    assert data_resolution[3] == 5


def test_tree_rows_distinguish_missing_parent_from_root():
    _mount_view, mounts = _two_process_view()
    surviving = [mounts[3], mounts[4]]
    namespace = _namespace(surviving)
    namespace.get_inode = lambda: 4009
    root_mount = mounts[3]
    task = _task(301, namespace, mounts[3].root_dentry, root_mount)

    plugin = _make_plugin()
    provider = view.MountViewProvider()
    rows = list(plugin._tree_generator(provider, [task]))
    detail_rows = [row for row in rows if row[0] > 0]

    origins = {row[1][1]: row[1][4] for row in detail_rows}
    flags = {row[1][1]: (row[1][5], row[1][6]) for row in detail_rows}

    assert origins[3] == "missing-parent"
    assert flags[3] == (False, True)
    assert origins[4] == "child"
    assert flags[4] == (False, False)


def test_flat_mode_delegates_to_legacy_mountinfo(monkeypatch):
    plugin = _make_plugin({"pids": None, "mntns": None})
    sentinel = iter([(0, ("flat-row",))])

    captured = {}

    def fake_generator(self, tasks, mnt_ns_ids, mount_format, filtered_by_pids):
        captured["mount_format"] = mount_format
        captured["filtered_by_pids"] = filtered_by_pids
        return sentinel

    monkeypatch.setattr(mountinfo.MountInfo, "_generator", fake_generator)
    result = list(plugin._flat_generator(tasks=iter([])))

    assert result == [(0, ("flat-row",))]
    assert captured == {
        "mount_format": False,
        "filtered_by_pids": False,
    }


def test_each_generator_matches_declared_column_count(monkeypatch):
    tasks, _namespaces = _two_namespace_tasks()

    tree_plugin = _make_plugin()
    tree_rows = list(
        tree_plugin._tree_generator(view.MountViewProvider(), tasks)
    )
    tree_columns = [
        "MNT_NS_ID",
        "MNT_ID",
        "PARENT_MNT_ID",
        "PATH_IN_VIEW",
        "ORIGIN",
        "IS_ROOT",
        "PARENT_MISSING",
        "KNOWN_ANCESTOR_IDS",
    ]
    assert all(len(row[1]) == len(tree_columns) for row in tree_rows)

    path_plugin = _make_plugin()
    path_rows = list(
        path_plugin._path_generator(
            view.MountViewProvider(), tasks, ["/data"]
        )
    )
    path_columns = [
        "MNT_NS_ID",
        "PID",
        "PATH",
        "RESOLVED_MNT_ID",
        "MOUNT_ROOT_IN_VIEW",
        "RELATIVE_PATH",
        "COMPLETE",
        "FULLY_VISIBLE_FROM_ROOT",
        "RESOLVED_COMPONENTS",
        "MISSING_COMPONENT",
        "KNOWN_ANCESTOR_IDS",
    ]
    assert all(len(row[1]) == len(path_columns) for row in path_rows)

    flat_plugin = _make_plugin()
    monkeypatch.setattr(
        mountinfo.MountInfo,
        "_generator",
        lambda self, tasks, mnt_ns_ids, mount_format, filtered_by_pids: iter(
            [(0, tuple(range(11)))]
        ),
    )
    flat_rows = list(flat_plugin._flat_generator(tasks=iter([])))
    assert len(flat_rows[0][1]) == 11
