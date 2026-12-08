"""Tests for replayable shared-image records built from GDB/MI records."""

import os
import tempfile
from pathlib import Path

from pygdbmi import gdbmiparser
from pygdbmi.gdbcontroller import GdbController
from pygdbmi.shared_images import (
    SharedImageRegistry,
    parse_console_shared_library_list,
    read_elf_build_id,
    sha256_file,
)


def _mi(line: str) -> dict:
    return gdbmiparser.parse_response(line)


def _load_event(
    name: str,
    *,
    start: int = 0x1000,
    end: int = 0x2000,
    build_id: str = "build-a",
    symbols_loaded: str = "1",
    host_name: str = "/build/a/libfoo.so",
) -> dict:
    return _mi(
        "=library-loaded,"
        f'id="/opt/app/{name}",'
        f'target-name="/opt/app/{name}",'
        f'host-name="{host_name}",'
        f'symbols-loaded="{symbols_loaded}",'
        'thread-group="i1",'
        f'build-id="{build_id}",'
        f'ranges=[{{from="{hex(start)}",to="{hex(end)}"}}]'
    )


def _unload_event(name: str, *, host_name: str = "/build/a/libfoo.so") -> dict:
    return _mi(
        "=library-unloaded,"
        f'id="/opt/app/{name}",'
        f'target-name="/opt/app/{name}",'
        f'host-name="{host_name}",'
        'thread-group="i1"'
    )


def _stop_event(address: int, *, thread_id: str = "1") -> dict:
    return _mi(
        "*stopped,"
        'reason="breakpoint-hit",'
        f'thread-id="{thread_id}",'
        f'frame={{addr="{hex(address)}",func="probe"}}'
    )


def test_overlapping_reloads_keep_old_image_and_gap_is_not_found() -> None:
    registry = SharedImageRegistry(window_size=8)
    registry.observe(_load_event("libfoo.so"))
    first_stop = registry.observe(_stop_event(0x1500))[0].stop

    registry.observe(_unload_event("libfoo.so"))
    gap_stop = registry.observe(_stop_event(0x1500))[0].stop

    # Deliberately reuse the file name and the exact same address range.
    registry.observe(
        _load_event(
            "libfoo.so",
            build_id="build-b",
            symbols_loaded="0",
            host_name="/build/b/libfoo.so",
        )
    )
    second_stop = registry.observe(_stop_event(0x1500))[0].stop

    first = registry.lookup_stop(first_stop)
    assert first.status == "found"
    assert first.image is not None
    assert first.image.identity == "build-a"
    assert first.image.identity_verified is True

    gap = registry.lookup_stop(gap_stop)
    assert gap.status == "not_found"
    assert gap.image is None

    second = registry.lookup_stop(second_stop)
    assert second.status == "found"
    assert second.image is not None
    assert second.image.identity == "build-b"

    current = registry.lookup(0x1500)
    assert current.status == "found"
    assert current.image is not None
    assert current.image.identity == "build-b"

    by_name = registry.lookup_by_filename("libfoo.so")
    assert [record.identity for record in by_name] == ["build-a", "build-b"]
    assert by_name[0].load_ordinal < by_name[1].load_ordinal


def test_delayed_ordinary_output_does_not_change_confirmed_order() -> None:
    registry = SharedImageRegistry(window_size=8)
    events = [
        _load_event("libfoo.so"),
        _mi('~"Reading symbols from libfoo.so...\\n"'),
        _stop_event(0x1500),
        _mi('@"ordinary target output that arrived late"'),
        _unload_event("libfoo.so"),
        _load_event("libfoo.so", build_id="build-b"),
        _mi('&"debugger log text that arrived even later"'),
        _stop_event(0x1500),
    ]
    registry.observe(events)

    first, second = registry.records
    assert (first.load_ordinal, first.unload_ordinal) == (1, 3)
    assert (second.load_ordinal, second.unload_ordinal) == (4, None)
    stop = registry.lookup_stop(registry.stops[0])
    assert stop.status == "found"
    assert stop.image is not None
    assert stop.image.identity == "build-a"


def test_symbol_failure_still_retains_identity_and_ranges() -> None:
    registry = SharedImageRegistry()
    registry.observe(
        _load_event(
            "libfoo.so",
            symbols_loaded="0",
            build_id="content-hash-a",
        )
    )
    stop = registry.observe(_stop_event(0x1500))[0].stop
    result = registry.lookup_stop(stop)

    assert result.status == "found"
    assert result.image is not None
    assert result.image.identity == "content-hash-a"
    assert result.image.symbol_status == "not-loaded"
    assert result.image.ranges[0].as_dict() == {"from": "0x1000", "to": "0x2000"}


def test_empty_identity_keeps_search_clue_and_lookup_is_unknown() -> None:
    registry = SharedImageRegistry()
    registry.observe(
        _mi(
            '=library-loaded,id="libunknown.so",symbols-loaded="0",'
            'ranges=[{from="0x1000",to="0x2000"}]'
        )
    )
    stop = registry.observe(_stop_event(0x1500))[0].stop

    result = registry.lookup_stop(stop)
    assert result.status == "unknown"
    assert result.image is not None
    assert result.image.identity is None
    assert result.image.identity_verified is False
    assert result.image.search_clues["id"] == "libunknown.so"

    assert [record.record_id for record in registry.lookup_by_filename("libunknown.so")] == [
        result.image.record_id
    ]
    assert registry.lookup(0x1500, include_unverified=False).status == "not_found"


def test_content_identity_distinguishes_same_basename() -> None:
    with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp_dir:
        tmp_path = Path(tmp_dir)
        first_path = tmp_path / "a" / "libsame.so"
        second_path = tmp_path / "b" / "libsame.so"
        first_path.parent.mkdir()
        second_path.parent.mkdir()
        first_path.write_bytes(b"first build content")
        second_path.write_bytes(b"second build content")

        registry = SharedImageRegistry(resolve_host_identity="sha256")
        for path in (first_path, second_path):
            registry.observe(
                _mi(
                    "=library-loaded,"
                    'id="/opt/app/libsame.so",'
                    'target-name="/opt/app/libsame.so",'
                    f'host-name="{path.as_posix()}",'
                    'symbols-loaded="0",thread-group="i1",'
                    'ranges=[{from="0x1000",to="0x2000"}]'
                )
            )
            registry.observe(_stop_event(0x1500))
            registry.observe(
                _mi(
                    "=library-unloaded,"
                    'id="/opt/app/libsame.so",'
                    f'host-name="{path.as_posix()}",thread-group="i1"'
                )
            )

        first_stop, second_stop = registry.stops
        first = registry.lookup_stop(first_stop)
        second = registry.lookup_stop(second_stop)
        assert first.status == "found"
        assert second.status == "found"
        assert first.image is not None and second.image is not None
        assert first.image.identity == sha256_file(first_path.as_posix())
        assert second.image.identity == sha256_file(second_path.as_posix())
        assert first.image.identity != second.image.identity
        assert len(registry.lookup_by_filename("libsame.so")) == 2


def test_gdb_load_list_fills_ranges_and_reports_mismatches() -> None:
    registry = SharedImageRegistry()
    registry.observe(
        _mi(
            '=library-loaded,id="/opt/app/libfoo.so",'
            'host-name="/build/a/libfoo.so",symbols-loaded="0",'
            'thread-group="i1"'
        )
    )
    report = registry.observe(
        _mi(
            "^done,shared-libraries=[{"
            'id="/opt/app/libfoo.so",'
            'target-name="/opt/app/libfoo.so",'
            'host-name="/build/a/libfoo.so",'
            'symbols-loaded="0",thread-group="i1",'
            'ranges=[{from="0x1000",to="0x2000"}]}]'
        )
    )
    assert report[0].kind == "load-list"
    assert registry.last_load_list_report is not None
    assert registry.last_load_list_report.is_consistent is True
    assert registry.records[0].ranges[0].as_dict() == {
        "from": "0x1000",
        "to": "0x2000",
    }
    assert registry.records[0].gdb_confirmed is True

    mismatched = registry.reconcile_load_list(
        [
            {
                "id": "/opt/app/libfoo.so",
                "ranges": [{"from": "0x1000", "to": "0x3000"}],
            }
        ]
    )
    assert mismatched.range_mismatches
    assert mismatched.is_consistent is False


def test_gdb_console_load_list_parser() -> None:
    text = (
        "From                To                  Syms Read   "
        "Shared Object Library\n"
        "0x00007ffff7fc1000  0x00007ffff7ffd000  Yes         "
        "/lib64/ld-linux-x86-64.so.2\n"
        "0x00007ffff7d89000  0x00007ffff7f4b000  Yes (*)     "
        "/lib/x86_64-linux-gnu/libc.so.6\n"
    )
    entries = parse_console_shared_library_list(text)
    assert [entry.file_name for entry in entries] == [
        "ld-linux-x86-64.so.2",
        "libc.so.6",
    ]
    assert entries[0].ranges[0].as_dict() == {
        "from": "0x7ffff7fc1000",
        "to": "0x7ffff7ffd000",
    }
    assert entries[0].symbols_loaded is True


def test_hundred_rounds_bounded_window_and_filename_lookup() -> None:
    registry = SharedImageRegistry(window_size=8, max_stops=8)
    stops = []
    for index in range(100):
        registry.observe(
            _load_event(
                "libcycle.so",
                build_id=f"build-{index}",
                symbols_loaded="0",
                host_name=f"/build/{index}/libcycle.so",
            )
        )
        stops.append(registry.observe(_stop_event(0x1500))[0].stop)
        registry.observe(
            _unload_event("libcycle.so", host_name=f"/build/{index}/libcycle.so")
        )

    stats = registry.stats
    assert stats.retained_images == 8
    assert stats.retained_stops == 8
    assert stats.active_images == 0
    assert len(registry.lookup_by_filename("libcycle.so")) == 8

    latest = registry.lookup_stop(stops[-1])
    assert latest.status == "found"
    assert latest.image is not None
    assert latest.image.identity == "build-99"

    oldest = registry.lookup_stop(stops[0])
    assert oldest.status == "evicted"

    # A normal register-derived stop can still be attached and queried after
    # the window has rotated.
    attached = registry.record_stop(
        0x1500, thread_id="1", reason="sigtrap", ordinal=stops[-1].ordinal
    )
    resolved = registry.lookup_stop(attached)
    assert resolved.status == "found"
    assert resolved.image is not None
    assert resolved.image.identity == "build-99"


def test_gdb_controller_registry_integration_without_spawning_gdb() -> None:
    controller = object.__new__(GdbController)
    controller.shared_image_registry = SharedImageRegistry(window_size=4)
    controller._observe_shared_images(
        [
            _load_event("libfoo.so"),
            _stop_event(0x1500),
            _unload_event("libfoo.so"),
        ]
    )
    records = controller.get_shared_images()
    assert len(records) == 1
    assert records[0].unload_ordinal is not None
    assert len(controller.get_shared_image_stops()) == 1

    result = controller.lookup_shared_image(
        0x1500, at=controller.get_shared_image_stops()[0]
    )
    assert result is not None
    assert result.status == "found"
    assert result.image is not None
    assert result.image.identity == "build-a"


def test_elf_build_id_reader_does_not_break_on_non_elf() -> None:
    with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp_dir:
        path = os.path.join(tmp_dir, "not-elf.so")
        with open(path, "wb") as file_obj:
            file_obj.write(b"not an elf")
        assert read_elf_build_id(path) is None
        assert os.path.exists(path)
