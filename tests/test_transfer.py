import pytest

from dvc_objects.db import ObjectDB
from dvc_objects.errors import (
    GroupTransferPrecheckError,
    GroupTransferPublishError,
    ObjectDBPermissionError,
)
from dvc_objects.fs.memory import MemoryFileSystem
from dvc_objects.transfer import GroupTransferReceipt, group_transfer, transfer


def test_transfer(memfs):
    src = ObjectDB(memfs, "/odb1")
    dest = ObjectDB(memfs, "/odb2")

    src.add_bytes("1234", b"content")
    assert transfer(src, dest, {"1234"}) == {"1234"}
    assert dest.exists("1234")


def test_group_transfer_publishes_group_atomically(memfs, monkeypatch):
    existing_oid = "aa000000000000000000000000000001"
    first_oid = "aa000000000000000000000000000002"
    second_oid = "aa000000000000000000000000000003"
    group = {existing_oid, first_oid, second_oid}

    src = ObjectDB(memfs, "/odb1")
    dest = ObjectDB(memfs, "/odb2")
    # An independent reader backed by the same store but with its own state.
    reader = ObjectDB(MemoryFileSystem(fs=memfs.fs), "/odb2")

    src.add_bytes(first_oid, b"first")
    src.add_bytes(second_oid, b"second")
    dest.add_bytes(existing_oid, b"original")

    real_put_file = memfs.put_file
    calls = {"count": 0}

    def flaky_put_file(fobj, path, *args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("simulated write failure")
        return real_put_file(fobj, path, *args, **kwargs)

    monkeypatch.setattr(memfs, "put_file", flaky_put_file)

    # The first staged write lands, the next real write fails.
    with pytest.raises(GroupTransferPublishError) as exc_info:
        group_transfer(src, dest, group)
    assert exc_info.value.oid == second_oid

    # The independent reader only sees the member that existed beforehand.
    assert reader.exists(existing_oid)
    assert not reader.exists(first_oid)
    assert not reader.exists(second_oid)
    assert reader.get(existing_oid).fs.cat_file(reader.oid_to_path(existing_oid)) == (
        b"original"
    )
    # Nothing from the failed attempt is staged or visible.
    assert all(not path.startswith("/odb2/.staging-") for path in memfs.find("/odb2"))

    # Resume writing and resubmit the whole group.
    receipt = group_transfer(src, dest, group)
    assert isinstance(receipt, GroupTransferReceipt)
    assert receipt.oids == frozenset(group)
    assert receipt.published == {first_oid, second_oid}
    assert receipt.existing == {existing_oid}
    assert receipt.missing == frozenset()

    # Both new members become visible together; the original is unchanged.
    assert reader.exists(first_oid)
    assert reader.exists(second_oid)
    assert reader.exists(existing_oid)
    assert reader.get(existing_oid).fs.cat_file(reader.oid_to_path(existing_oid)) == (
        b"original"
    )
    assert reader.get(first_oid).fs.cat_file(reader.oid_to_path(first_oid)) == b"first"
    assert reader.get(second_oid).fs.cat_file(
        reader.oid_to_path(second_oid)
    ) == b"second"


def test_group_transfer_precheck_missing(memfs):
    src = ObjectDB(memfs, "/odb1")
    dest = ObjectDB(memfs, "/odb2")

    with pytest.raises(GroupTransferPrecheckError) as exc_info:
        group_transfer(src, dest, {"1234", "5678"})
    assert exc_info.value.missing == {"1234", "5678"}
    assert not dest.exists("1234")
    assert not dest.exists("5678")


def test_group_transfer_all_existing_is_noop(memfs, monkeypatch):
    oid = "aa000000000000000000000000000001"
    src = ObjectDB(memfs, "/odb1")
    dest = ObjectDB(memfs, "/odb2")
    src.add_bytes(oid, b"content")
    dest.add_bytes(oid, b"content")

    put_file_calls = []

    def counting_put_file(*args, **kwargs):
        put_file_calls.append(args)

    monkeypatch.setattr(memfs, "put_file", counting_put_file)
    receipt = group_transfer(src, dest, {oid})

    assert put_file_calls == []
    assert receipt.published == frozenset()
    assert receipt.existing == {oid}


def test_group_transfer_read_only(memfs):
    src = ObjectDB(memfs, "/odb1")
    dest = ObjectDB(memfs, "/odb2", read_only=True)
    src.add_bytes("1234", b"content")

    with pytest.raises(ObjectDBPermissionError):
        group_transfer(src, dest, {"1234"})
