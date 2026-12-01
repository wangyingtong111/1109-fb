"""Business policies governing block migration."""

from __future__ import annotations

import enum


class PartMergePolicy(enum.Enum):
    """How to treat source parts that are byte-for-byte identical.

    When two source documents (or two relationships within a migration) refer to parts
    having the same content type and payload, the caller gets to decide whether those
    converge onto a single target part or stay independent.
    """

    DUPLICATE = "duplicate"
    """Always create a distinct target part for each distinct source part.

    This is the safe default: the migrated content is fully isolated, so later changes
    to one copy can never affect another.
    """

    MERGE_IDENTICAL = "merge_identical"
    """Reuse an existing target part when an identical one (same content type and
    SHA-1 of the blob) has already been migrated into the target package.

    Use this when storage deduplication is preferred and shared parts are acceptable to
    the business rules.
    """


class BookmarkPolicy(enum.Enum):
    """How to handle bookmark-name collisions when migrating a block."""

    RENAME_ON_COLLISION = "rename_on_collision"
    """When a migrated bookmark name already exists in the target story, give the
    migrated bookmark a unique name and rewrite internal anchors that point at it.

    This is the default and keeps internal jump links working after migration.
    """

    KEEP_NAME = "keep_name"
    """Keep the original bookmark name even if it collides.

    The resulting package may contain duplicate bookmark names, matching Word's
    permissive behavior; internal anchors are left untouched.
    """
