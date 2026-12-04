from dataclasses import dataclass
from secrets import token_urlsafe
from typing import TYPE_CHECKING, Optional

from .errors import (
    GroupTransferPrecheckError,
    GroupTransferPublishError,
    ObjectDBPermissionError,
)

if TYPE_CHECKING:
    from .db import ObjectDB


def transfer(
    src: "ObjectDB", dest: "ObjectDB", oids: set["str"], jobs: Optional[int] = None
) -> set["str"]:
    src_exists = set(src.oids_exist(oids, jobs=jobs))
    src_missing = oids - src_exists

    dest_exists = set(dest.oids_exist(oids, jobs=jobs))
    dest_missing = oids - dest_exists

    missing = dest_missing & src_missing
    new = src_exists - dest_exists

    for oid in new:
        path = src.oid_to_path(oid)
        dest.add(path, src.fs, oid)

    if missing:
        raise Exception("missing objects", missing)
    return new


@dataclass(frozen=True)
class GroupTransferReceipt:
    """Outcome of a group publish transfer.

    Attributes:
        oids: Every object in the requested group.
        published: Objects newly written by this group publish.
        existing: Objects that were already readable at the destination and
            were neither retransmitted nor touched on failure.
        missing: Objects missing from the source after the precheck.
    """

    oids: frozenset[str]
    published: frozenset[str]
    existing: frozenset[str]
    missing: frozenset[str]


def group_transfer(
    src: "ObjectDB", dest: "ObjectDB", oids: set[str], jobs: Optional[int] = None
) -> GroupTransferReceipt:
    """Publish a related group of objects atomically.

    New objects are staged in a private area first and only become readable
    through the regular object path once the whole group is committed. If a
    precheck or a write fails, the staging area is discarded and previously
    published objects (including destination members that predate this call)
    stay untouched.

    Raises:
        GroupTransferPrecheckError: one or more objects are missing on the
            source, before any write is attempted.
        GroupTransferPublishError: a staged write or the publish commit
            failed.
    """
    if dest.read_only:
        raise ObjectDBPermissionError("Cannot add to read-only ODB")

    group = frozenset(oids)

    dest_exists = frozenset(dest.oids_exist(group, jobs=jobs))
    dest_missing = group - dest_exists

    # Only members the destination does not already publish need a source copy.
    src_exists = frozenset(src.oids_exist(dest_missing, jobs=jobs))
    src_missing = dest_missing - src_exists
    if src_missing:
        raise GroupTransferPrecheckError(set(src_missing))

    new = src_exists - dest_exists

    transaction = token_urlsafe(16)
    try:
        for oid in sorted(new):
            try:
                with src.fs.open(src.oid_to_path(oid), mode="rb") as fobj:
                    dest.add_staged_bytes(transaction, oid, fobj)
            except ObjectDBPermissionError:
                raise
            except Exception as exc:
                raise GroupTransferPublishError(oid, exc) from exc

        for oid in sorted(new):
            try:
                dest.commit_staged(transaction, oid)
            except ObjectDBPermissionError:
                raise
            except Exception as exc:
                raise GroupTransferPublishError(oid, exc) from exc
    finally:
        dest.discard_staging(transaction)

    return GroupTransferReceipt(
        oids=group,
        published=new,
        existing=dest_exists,
        missing=frozenset(),
    )
