"""Result objects describing what a block migration carried across."""

from __future__ import annotations

import enum
from dataclasses import dataclass

from docx.opc.constants import RELATIONSHIP_TYPE as RT


class BookmarkTargetStatus(enum.Enum):
    """Whether an internal bookmark reference kept a resolvable target."""

    TARGET_COPIED = "target_copied"
    """The bookmark the anchor names was inside the copied block subtree and was
    brought across, so the internal link remains resolvable in the target."""

    TARGET_OUTSIDE_SELECTION = "target_outside_selection"
    """The anchor names a bookmark in the source story that was not part of the copied
    block. The reference was carried over verbatim but has no matching bookmark in the
    target package."""

    TARGET_MISSING_IN_SOURCE = "target_missing_in_source"
    """The anchor does not match any bookmark even in the source story; the reference
    was already dangling before migration."""


@dataclass(frozen=True)
class MigratedRelationship:
    """A single relationship remapped while migrating a block subtree.

    `source_rId` is the rId as it appeared in the source XML; `target_rId` is the new
    rId allocated on the target part. `source_partname` identifies the part on which the
    source relationship was registered, `is_external` distinguishes external links from
    internal part relationships, and `target_ref` is the external URI (external
    relationships) or target partname (internal relationships) as it appears in the
    source package.
    """

    source_partname: str
    source_rId: str
    target_rId: str
    reltype: str
    is_external: bool
    target_ref: str


@dataclass(frozen=True)
class MigratedPart:
    """A package part brought into the target package by the migration."""

    source_partname: str
    target_partname: str
    content_type: str
    reused: bool
    """True when an identical part already present in the target package was reused
    instead of creating a new one (only possible under the merge-identical policy)."""


@dataclass(frozen=True)
class BookmarkReference:
    """An internal (anchor-based) hyperlink reference encountered in the copied block.


    `anchor` is the bookmark name referenced by the hyperlink; `status` explains whether
    a bookmark of that name was migrated along with the block.
    """

    anchor: str
    status: BookmarkTargetStatus


@dataclass(frozen=True)
class BlockCopyResult:
    """Summary of everything a :class:`~docx.blockcopy.engine.BlockMigrator` migration
    did.

    The collections let callers audit the migration, in particular verifying that each
    external link kept its original address and that each internal bookmark reference
    has a target.
    """

    relationships: tuple[MigratedRelationship, ...]
    parts: tuple[MigratedPart, ...]
    bookmark_references: tuple[BookmarkReference, ...]

    @property
    def external_hyperlinks(self) -> tuple[MigratedRelationship, ...]:
        """The subset of migrated relationships that are external hyperlinks."""
        return tuple(
            rel
            for rel in self.relationships
            if rel.is_external and rel.reltype == RT.HYPERLINK
        )
