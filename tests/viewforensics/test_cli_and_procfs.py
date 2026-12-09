"""Tests for the CLI surface and the procfs evidence source."""

import json
import os

from pygdbmi.viewforensics.cli import main
from pygdbmi.viewforensics.sources import ProcfsSource


def _write(path, content):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)


def test_procfs_source_reads_fixture_root(tmp_path):
    proc_root = tmp_path / "proc"
    pid_dir = proc_root / "4242"
    os.makedirs(str(pid_dir))
    maps_text = "00001000-00002000 rw-p 00000000 fd:00 7 /run/app\n"
    _write(str(pid_dir / "maps"), maps_text)
    payload = bytes(range(16))
    with open(str(pid_dir / "mem"), "wb") as handle:
        handle.write(b"\x00" * 0x1000)
        handle.seek(0x1000)
        handle.write(payload)

    source = ProcfsSource(4242, root=str(proc_root))
    assert source.read_maps() == maps_text
    assert source.read_memory(0x1000, 16) == payload
    source.close()


def test_cli_capture_replay_and_compare(tmp_path):
    proc_root = tmp_path / "proc"
    pid_dir = proc_root / "99"
    os.makedirs(str(pid_dir))
    maps_text = (
        "00010000-00014000 rw-p 00000000 fd:00 1 /run/app\n"
        "00020000-00024000 rw-p 00000000 fd:00 1 /run/app\n"
    )
    _write(str(pid_dir / "maps"), maps_text)
    with open(str(pid_dir / "mem"), "wb") as handle:
        handle.write(b"\x00" * 0x30000)
        handle.seek(0x10000)
        handle.write(b"a" * 0x1000)
        handle.seek(0x20000)
        handle.write(b"b" * 0x1000)

    # Monkeypatch ProcfsSource default root via a small wrapper module path.
    import pygdbmi.viewforensics.cli as cli_module

    original_init = ProcfsSource.__init__

    def patched_init(self, pid, root="/proc"):
        original_init(self, pid, root=str(proc_root))

    cli_module.ProcfsSource.__init__ = patched_init
    try:
        bundle_dir = str(tmp_path / "bundle")
        exit_code = main(
            [
                "capture",
                "--pid",
                "99",
                "--observation-id",
                "round-1",
                "--view",
                "view_a:0x10000:4096",
                "--view",
                "view_b:0x20000:4096",
                "--bundle",
                bundle_dir,
            ]
        )
        assert exit_code == 0

        replay_output = main(
            [
                "replay",
                "--bundle",
                bundle_dir,
                "--observation-id",
                "round-1",
            ]
        )
        assert replay_output == 0

        compare_code = main(
            [
                "compare",
                "--bundle",
                bundle_dir,
                "--first",
                "round-1",
                "--second",
                "round-1",
            ]
        )
        assert compare_code == 0
    finally:
        cli_module.ProcfsSource.__init__ = original_init

    manifest_path = os.path.join(
        bundle_dir, "observations", "round-1", "manifest.json"
    )
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    assert manifest["report"]["verdict"] == "disjoint_copy"
