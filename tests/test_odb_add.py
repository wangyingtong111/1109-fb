import errno
import os
import shutil
from os import fspath
from pathlib import Path

import pytest

from dvc_objects.db import AddReport, AddResult, Mutability, ObjectDB
from dvc_objects.fs.local import localfs


@pytest.fixture
def tmp_path(request):
    # deterministic, per-test directory; avoids relying on the platform temp
    # dir (which may be restricted in some sandboxes)
    root = Path(__file__).parent / ".test_tmp"
    path = root / request.node.name
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def local_odb(tmp_path):
    odb_path = tmp_path / "odb"
    odb_path.mkdir()
    return ObjectDB(localfs, fspath(odb_path))


def _write(path, content):
    with open(path, "wb") as fobj:
        fobj.write(content)


def test_add_ex_mixed_mutability_in_same_prefix(tmp_path, local_odb):
    # both objects land in the same oid prefix directory ("11/")
    sealed_oid = "11aaaa00000000000000000000000001"
    volatile_oid = "11bbbb00000000000000000000000002"

    src_dir = tmp_path / "src"
    src_dir.mkdir()
    sealed_path = src_dir / "sealed"
    volatile_path = src_dir / "volatile"
    _write(fspath(sealed_path), b"sealed content")
    _write(fspath(volatile_path), b"mutable v1")

    report = local_odb.add_ex(
        [fspath(sealed_path), fspath(volatile_path)],
        localfs,
        [sealed_oid, volatile_oid],
        hardlink=True,
        mutability=[Mutability.IMMUTABLE, Mutability.MUTABLE],
    )

    assert isinstance(report, AddReport)
    assert report.added == 2
    assert {type(item) for item in report} == {AddResult}

    sealed_result = report.by_oid[sealed_oid]
    volatile_result = report.by_oid[volatile_oid]

    # sealed artifact keeps a shared-data link, never a plain copy
    assert sealed_result.mutability == "immutable"
    assert sealed_result.link in {"reflink", "hardlink"}

    # still-changing source is stored as an independent copy
    assert volatile_result.mutability == "mutable"
    assert volatile_result.link == "copy"
    assert volatile_result.reason is None

    # both objects are readable from the object db
    assert local_odb.exists(sealed_oid)
    assert local_odb.exists(volatile_oid)

    sealed_obj = local_odb.oid_to_path(sealed_oid)
    volatile_obj = local_odb.oid_to_path(volatile_oid)

    # the sealed object really shares its data with the source when linked
    if sealed_result.link == "hardlink":
        assert os.stat(sealed_obj).st_ino == os.stat(fspath(sealed_path)).st_ino

    # rewriting the mutable source after add must not affect the stored object
    _write(fspath(volatile_path), b"mutable v2 rewritten")
    with open(volatile_obj, "rb") as fobj:
        assert fobj.read() == b"mutable v1"

    # the report aggregates the write methods used across the batch
    assert "copy" in report.links


def test_unknown_mutability_label_copies_and_keeps_label(tmp_path, local_odb):
    unknown_oid = "22aaaa00000000000000000000000001"
    sealed_oid = "22bbbb00000000000000000000000002"

    unknown_path = tmp_path / "unknown_src"
    sealed_path = tmp_path / "sealed_src"
    _write(fspath(unknown_path), b"unknown")
    _write(fspath(sealed_path), b"sealed")

    report = local_odb.add_ex(
        [fspath(unknown_path), fspath(sealed_path)],
        localfs,
        [unknown_oid, sealed_oid],
        hardlink=True,
        mutability=["mystery", Mutability.IMMUTABLE],
    )

    unknown_result = report.by_oid[unknown_oid]
    sealed_result = report.by_oid[sealed_oid]

    assert unknown_result.link == "copy"
    assert unknown_result.mutability == "mystery"
    assert unknown_result.reason is not None
    assert "unknown mutability" in unknown_result.reason

    # the following entry is resolved independently and is still allowed to
    # link rather than inheriting the previous entry's copy fallback
    assert sealed_result.link in {"reflink", "hardlink"}


def test_link_failure_degrades_to_copy_per_file(tmp_path, local_odb, monkeypatch):
    first_oid = "33aaaa00000000000000000000000001"
    second_oid = "33bbbb00000000000000000000000002"
    first_path = tmp_path / "first"
    second_path = tmp_path / "second"
    _write(fspath(first_path), b"first")
    _write(fspath(second_path), b"second")

    attempts = []

    def broken_link(path1, path2):
        attempts.append(path1)
        raise OSError(errno.ENOTSUP, "hardlink is not supported")

    monkeypatch.setattr(localfs.fs, "link", broken_link)

    report = local_odb.add_ex(
        [fspath(first_path), fspath(second_path)],
        localfs,
        [first_oid, second_oid],
        hardlink=True,
        mutability=[Mutability.IMMUTABLE, Mutability.IMMUTABLE],
    )

    # every entry retried linking on its own instead of inheriting the
    # earlier copy fallback
    assert len(attempts) == 2

    for oid, path in ((first_oid, first_path), (second_oid, second_path)):
        result = report.by_oid[oid]
        assert result.link == "copy"
        assert result.reason is not None
        assert "fell back to 'copy'" in result.reason
        with open(local_odb.oid_to_path(oid), "rb") as fobj:
            assert fobj.read() == path.read_bytes()


def test_unsupported_link_fs_degrades_to_copy(memfs):
    odb = ObjectDB(memfs, "/odb")
    memfs.pipe({"sealed": b"sealed"})

    report = odb.add_ex(
        "/sealed",
        memfs,
        "44aaaa00000000000000000000000001",
        hardlink=True,
        mutability=Mutability.IMMUTABLE,
    )

    result = report.by_oid["44aaaa00000000000000000000000001"]
    assert result.link == "copy"
    assert result.reason is not None
    assert memfs.cat_file(odb.oid_to_path("44aaaa00000000000000000000000001")) == (
        b"sealed"
    )


def test_legacy_add_returns_count_and_keeps_semantics(tmp_path, local_odb):
    oid = "55aaaa00000000000000000000000001"
    source = tmp_path / "source"
    _write(fspath(source), b"legacy")

    added = local_odb.add(fspath(source), localfs, oid, hardlink=True)
    assert isinstance(added, int)
    assert added == 1
    assert local_odb.exists(oid)

    # re-adding an existing oid is skipped and reports nothing new
    assert local_odb.add(fspath(source), localfs, oid, hardlink=True) == 0


def test_add_ex_on_error(tmp_path, local_odb):
    oid = "66aaaa00000000000000000000000001"
    missing = tmp_path / "does-not-exist"

    errors = []
    report = local_odb.add_ex(
        fspath(missing),
        localfs,
        oid,
        mutability=Mutability.MUTABLE,
        on_error=lambda failed_oid, exc: errors.append((failed_oid, exc)),
    )

    assert report.added == 0
    assert errors and errors[0][0] == oid
    assert isinstance(errors[0][1], FileNotFoundError)

    with pytest.raises(FileNotFoundError):
        local_odb.add_ex(
            fspath(missing), localfs, oid, mutability=Mutability.MUTABLE
        )


def test_add_ex_accepts_plain_string_labels(tmp_path, local_odb):
    oid = "77aaaa00000000000000000000000001"
    source = tmp_path / "source"
    _write(fspath(source), b"plain-label")

    report = local_odb.add_ex(
        fspath(source), localfs, oid, hardlink=True, mutability="immutable"
    )
    result = report.by_oid[oid]
    assert result.mutability == "immutable"
    assert result.link in {"reflink", "hardlink"}


def test_cross_filesystem_link_falls_back_to_copy(tmp_path, local_odb, monkeypatch):
    oid = "88aaaa00000000000000000000000001"
    source = tmp_path / "source"
    _write(fspath(source), b"cross-fs")

    def exdev_link(path1, path2):
        raise OSError(errno.EXDEV, "can't link across filesystems")

    monkeypatch.setattr(localfs, "reflink", exdev_link)

    report = local_odb.add_ex(
        fspath(source), localfs, oid, mutability=Mutability.IMMUTABLE
    )
    result = report.by_oid[oid]

    assert result.link == "copy"
    assert result.reason is not None
    assert str(errno.EXDEV) in result.reason
    assert "fell back to 'copy'" in result.reason
    with open(local_odb.oid_to_path(oid), "rb") as fobj:
        assert fobj.read() == b"cross-fs"
