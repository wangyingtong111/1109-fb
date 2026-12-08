# This file is Copyright 2026 Volatility Foundation and licensed under the Volatility Software License 1.0
# which is available at https://www.volatilityfoundation.org/license/vsl-v1.0
#
"""Per-process interpretation of the Linux mount tree.

The raw mount namespace only enumerates anonymous ``mount`` structures together
with their kernel-side parent links.  Nothing in that flat enumeration tells the
analyst which of those mounts are reachable from a particular process root, how
bind mounts and nested, view-private mounts overlay each other for that process,
or how far an observed mount can be traced towards ``/`` when part of the sample
is missing.

The :class:`~volatility3.plugins.linux.mounttree.view.MountView` built here keeps
the mount tree as a directed graph of parent/child links and answers path
queries the way the kernel resolves them for a given process: each component is
walked inside the current mount and every mount boundary is crossed with the
kernel ``follow_mount`` semantics.  Views are shared between every process living
in the same mount namespace, so a full report never materializes the same
intermediate tree twice.

These modules should only be imported from volatility3.plugins NOT
volatility3.framework.plugins.
"""
