# This file is Copyright 2026 Volatility Foundation and licensed under the Volatility Software License 1.0
# which is available at https://www.volatilityfoundation.org/license/vsl-v1.0
#
"""Renders the per-process mount tree and answers per-view path queries."""

from typing import Iterable, List, Tuple

from volatility3.framework import interfaces, renderers
from volatility3.framework.configuration import requirements
from volatility3.framework.interfaces import plugins
from volatility3.plugins.linux import mountinfo, pslist
from volatility3.plugins.linux.mounttree import view


class MountTree(plugins.PluginInterface):
    """Shows the mount hierarchy as each process observes it.

    Three output shapes are supported:

    * default: an indented mount tree per mount namespace, explicitly
      separating genuine roots from subtrees whose parent mount is missing
      from the sample;
    * ``paths``: per-process resolution of caller supplied absolute paths,
      reporting the terminal mount together with the supported ancestor
      range;
    * ``flat``: the historical flat mountinfo rows, kept byte-for-byte
      compatible with :class:`~volatility3.plugins.linux.mountinfo.MountInfo`.
    """

    _required_framework_version = (2, 2, 0)
    _version = (1, 0, 0)

    @classmethod
    def get_requirements(cls) -> List[interfaces.configuration.RequirementInterface]:
        return [
            requirements.ModuleRequirement(
                name="kernel",
                description="Linux kernel",
                architectures=["Intel32", "Intel64"],
            ),
            requirements.VersionRequirement(
                name="pslist", component=pslist.PsList, version=(4, 0, 0)
            ),
            requirements.VersionRequirement(
                name="mountinfo",
                component=mountinfo.MountInfo,
                version=(1, 2, 0),
            ),
            requirements.ListRequirement(
                name="pids",
                description="Filter on specific process IDs.",
                element_type=int,
                optional=True,
            ),
            requirements.ListRequirement(
                name="paths",
                description="Absolute paths to resolve from each selected "
                "process's mount view.",
                element_type=str,
                optional=True,
            ),
            requirements.BooleanRequirement(
                name="flat",
                description="Emit the legacy flat mountinfo rows instead of "
                "the hierarchical view.",
                optional=True,
                default=False,
            ),
        ]

    @staticmethod
    def _iter_tasks_with_mounts(tasks: Iterable):
        """Yields ``(task, namespace)`` only for tasks exposing a readable
        mount namespace, mirroring the guard used by the flat plugin."""
        for task in tasks:
            if not (
                task
                and task.fs
                and task.fs.is_readable()
                and task.nsproxy
                and task.nsproxy.is_readable()
                and task.nsproxy.mnt_ns
                and task.nsproxy.mnt_ns.is_readable()
            ):
                continue
            yield task, task.nsproxy.mnt_ns

    @staticmethod
    def _namespace_id(namespace) -> interfaces.renderers.BaseAbsentValue:
        try:
            return namespace.get_inode()
        except AttributeError:
            return renderers.NotAvailableValue()

    def _tree_generator(
        self,
        provider: view.MountViewProvider,
        tasks: Iterable,
    ) -> Iterable[Tuple[int, Tuple]]:
        seen_namespaces = set()
        for task, namespace in self._iter_tasks_with_mounts(tasks):
            key = int(namespace.vol.offset)
            if key in seen_namespaces:
                continue
            seen_namespaces.add(key)
            namespace_id = self._namespace_id(namespace)
            mount_view = provider.get_view(namespace, task=task)

            yield 0, (
                namespace_id,
                renderers.NotApplicableValue(),
                renderers.NotApplicableValue(),
                f"namespace root ({len(mount_view.nodes)} mounts)",
                renderers.NotApplicableValue(),
                renderers.NotApplicableValue(),
                renderers.NotApplicableValue(),
                renderers.NotApplicableValue(),
            )
            for depth, node in mount_view.walk_tree():
                ancestry = (
                    ",".join(str(ancestor) for ancestor in node.known_ancestor_ids)
                    if node.known_ancestor_ids
                    else renderers.NotAvailableValue()
                )
                origin = self._node_origin(node)
                yield depth + 1, (
                    namespace_id,
                    node.mnt_id,
                    node.parent_id
                    if node.parent_id is not None
                    else renderers.NotAvailableValue(),
                    node.display_path,
                    origin,
                    bool(node.is_root),
                    bool(node.parent_missing),
                    ancestry,
                )

    @staticmethod
    def _node_origin(node: view.MountNode) -> str:
        if node.is_root:
            return "root"
        if node.parent_missing:
            return "missing-parent"
        return "child"

    def _path_generator(
        self,
        provider: view.MountViewProvider,
        tasks: Iterable,
        requested_paths: List[str],
    ) -> Iterable[Tuple[int, Tuple]]:
        for task, namespace in self._iter_tasks_with_mounts(tasks):
            namespace_id = self._namespace_id(namespace)
            mount_view = provider.get_view(namespace, task=task)
            for requested_path in requested_paths:
                resolution = mount_view.resolve(requested_path)
                ancestry = (
                    ",".join(
                        str(ancestor)
                        for ancestor in resolution.known_ancestor_ids
                    )
                    if resolution.known_ancestor_ids
                    else renderers.NotAvailableValue()
                )
                relative = "/".join(resolution.relative_path)
                yield 0, (
                    namespace_id,
                    int(task.pid),
                    requested_path,
                    resolution.mount_id,
                    resolution.display_path,
                    "/" + relative if relative else "/",
                    resolution.complete,
                    resolution.fully_visible,
                    resolution.resolved_components,
                    resolution.missing_component
                    if resolution.missing_component is not None
                    else renderers.NotApplicableValue(),
                    ancestry,
                )

    def _flat_generator(self, tasks: Iterable) -> Iterable[Tuple[int, Tuple]]:
        # Reuse the proven flat implementation so the legacy output shape is
        # guaranteed to stay compatible; only the entry point is new.
        return mountinfo.MountInfo._generator(
            self,
            tasks,
            mnt_ns_ids=self.config.get("mntns") or [],
            mount_format=False,
            filtered_by_pids=bool(self.config.get("pids")),
        )

    def run(self):
        pids = self.config.get("pids")
        requested_paths = self.config.get("paths")
        flat_mode = self.config.get("flat")

        pid_filter = pslist.PsList.create_pid_filter(pids)
        tasks = list(
            pslist.PsList.list_tasks(
                self.context, self.config["kernel"], filter_func=pid_filter
            )
        )

        if flat_mode:
            columns = [
                ("MNT_NS_ID", int),
                ("MOUNT ID", int),
                ("PARENT_ID", int),
                ("MAJOR:MINOR", str),
                ("ROOT", str),
                ("MOUNT_POINT", str),
                ("MOUNT_OPTIONS", str),
                ("FIELDS", str),
                ("FSTYPE", str),
                ("MOUNT_SRC", str),
                ("SB_OPTIONS", str),
            ]
            if pids:
                columns.insert(1, ("PID", int))
            return renderers.TreeGrid(columns, self._flat_generator(tasks))

        if requested_paths:
            provider = view.MountViewProvider()
            columns = [
                ("MNT_NS_ID", int),
                ("PID", int),
                ("PATH", str),
                ("RESOLVED_MNT_ID", int),
                ("MOUNT_ROOT_IN_VIEW", str),
                ("RELATIVE_PATH", str),
                ("COMPLETE", bool),
                ("FULLY_VISIBLE_FROM_ROOT", bool),
                ("RESOLVED_COMPONENTS", int),
                ("MISSING_COMPONENT", str),
                ("KNOWN_ANCESTOR_IDS", str),
            ]
            return renderers.TreeGrid(
                columns,
                self._path_generator(provider, tasks, requested_paths),
            )

        provider = view.MountViewProvider()
        columns = [
            ("MNT_NS_ID", int),
            ("MNT_ID", int),
            ("PARENT_MNT_ID", int),
            ("PATH_IN_VIEW", str),
            ("ORIGIN", str),
            ("IS_ROOT", bool),
            ("PARENT_MISSING", bool),
            ("KNOWN_ANCESTOR_IDS", str),
        ]
        return renderers.TreeGrid(
            columns, self._tree_generator(provider, tasks)
        )
