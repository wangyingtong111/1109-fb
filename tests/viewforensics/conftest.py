"""Shared fixtures for view forensics tests."""

import os
import shutil
from typing import Dict, List, Tuple

import pytest

from pygdbmi.viewforensics.sources import InMemorySource


def make_maps(segments: List[Tuple[int, int, str, str]]) -> str:
    """Build procfs-style maps text from (start, end, perms, path) tuples."""

    lines = []
    for start, end, perms, path in segments:
        lines.append(
            "%012x-%012x %s 00000000 fd:00 1234 %s"
            % (start, end, perms, path)
        )
    return "\n".join(lines) + "\n"


def make_source(
    maps_text: str, chunks: Dict[Tuple[int, int], bytes]
) -> InMemorySource:
    memory = {address: data for (address, _size), data in chunks.items()}
    return InMemorySource(maps_text, memory)


@pytest.fixture
def builder():
    return type(
        "Builder",
        (),
        {
            "make_maps": staticmethod(make_maps),
            "make_source": staticmethod(make_source),
        },
    )


@pytest.fixture
def tmp_path(request):
    """Return a writable per-test directory.

    The sandbox on some hosts denies immediate enumeration of directories
    created with ``tempfile.mkdtemp`` (which pytest uses internally).
    Pre-creating the per-test directory with plain ``os.makedirs`` under a
    known healthy base avoids that race while keeping tests isolated by node
    id.  Override the base with ``VIEW_FORENSICS_TMP`` when needed.
    """

    base = os.environ.get(
        "VIEW_FORENSICS_TMP",
        os.path.join(os.getcwd(), ".tmp-clean", "base", "precreated"),
    )
    safe_name = request.node.nodeid.replace("/", "_").replace("::", "__")
    target = os.path.join(base, safe_name)
    if os.path.exists(target):
        shutil.rmtree(target)
    os.makedirs(target, exist_ok=True)
    import pathlib

    return pathlib.Path(target)
