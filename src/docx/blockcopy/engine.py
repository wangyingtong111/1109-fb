"""Engine that migrates a block item, and its relationship graph, between parts."""

from __future__ import annotations

import hashlib
from copy import deepcopy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from docx.blockcopy.exceptions import RelationshipNotFoundError
from docx.blockcopy.policy import BookmarkPolicy, PartMergePolicy
from docx.blockcopy.result import (
    BlockCopyResult,
    BookmarkReference,
    BookmarkTargetStatus,
    MigratedPart,
    MigratedRelationship,
)
from docx.oxml.ns import qn
from docx.opc.packuri import PackURI
from docx.opc.part import XmlPart

if TYPE_CHECKING:
    from lxml.etree import _Element

    from docx.opc.part import Part
    from docx.oxml.xmlchemy import BaseOxmlElement
    from docx.package import Package
    from docx.parts.story import StoryPart


_R_ID_ATTRS = (qn("r:id"), qn("r:embed"), qn("r:link"))


@dataclass
class _PartMigration:
    """Migration state for one source part.

    For the story part that hosts the copied block, no physical target copy is made;
    only the relationships the block references are recreated on the destination story
    part. Every other (related) source part gets a fresh target copy.
    """

    source_part: Part
    host_part: Part
    # source rId -> rId allocated on the host (target) part
    rId_map: dict[str, str] = field(default_factory=dict)


class BlockMigrator:
    """Copy block items between story parts while preserving relationship fidelity.

    A single migrator instance may be reused for several migrations into the same
    target package. Reusing it allows the ``MERGE_IDENTICAL`` policy to deduplicate
    parts across migrations; under the default ``DUPLICATE`` policy reuse has no other
    observable effect.
    """

    def __init__(
        self,
        part_merge_policy: PartMergePolicy = PartMergePolicy.DUPLICATE,
        bookmark_policy: BookmarkPolicy = BookmarkPolicy.RENAME_ON_COLLISION,
    ):
        self._part_merge_policy = part_merge_policy
        self._bookmark_policy = bookmark_policy
        # parts already placed in the target package, keyed for merge lookups
        self._merge_cache: dict[tuple[str, str], Part] = {}
        # source part identity -> target copy, guaranteeing one copy per source part
        # and giving relationship cycles something to resolve to
        self._part_by_source: dict[int, Part] = {}
        self._allocated_partnames: set[str] = set()
        # source bookmark name -> name it received on collision, retained across calls
        self._bookmark_rename: dict[str, str] = {}

    @property
    def part_merge_policy(self) -> PartMergePolicy:
        """The policy this migrator applies when source parts are identical."""
        return self._part_merge_policy

    @property
    def bookmark_policy(self) -> BookmarkPolicy:
        """The policy this migrator applies to bookmark-name collisions."""
        return self._bookmark_policy

    def migrate_block(
        self,
        source_block_element: BaseOxmlElement,
        source_part: StoryPart,
        target_part: StoryPart,
    ) -> tuple[BaseOxmlElement, BlockCopyResult]:
        """Return a deep copy of `source_block_element` migrated into `target_part`.

        The returned element is not yet inserted into the target story; the caller is
        responsible for placement. Every relationship referenced by the block subtree is
        recreated on the target side and each rId in the returned subtree is rewritten
        to its target-side replacement.

        Validation happens before the target package is mutated, so on error the target
        document and its existing relationships are left untouched.
        """
        target_package = target_part.package
        assert target_package is not None

        # -- phase 1: validate against the source, mutating nothing ------------------
        referenced_rIds = self._referenced_rIds(source_block_element)
        for element, rId in referenced_rIds:
            if rId not in source_part.rels:
                raise RelationshipNotFoundError(source_part.partname, rId, element.tag)

        cloned_element = deepcopy(source_block_element)

        # -- phase 2: build the relationship graph in the target package -------------
        root = _PartMigration(source_part=source_part, host_part=target_part)
        realized_parts: list[MigratedPart] = []
        realized_rels: list[MigratedRelationship] = []

        # track every mutation so a failure partway through leaves the target package
        # exactly as it was before the call
        added_rels: list[tuple[Part, str]] = []
        added_parts: list[Part] = []
        previous_image_parts = list(target_package.image_parts)

        try:
            for _, rId in referenced_rIds:
                if rId in root.rId_map:
                    continue
                self._migrate_relationship(
                    source_part.rels[rId],
                    rId,
                    root,
                    target_package,
                    realized_parts,
                    realized_rels,
                    added_rels,
                    added_parts,
                )

            self._rewrite_rids(cloned_element, root.rId_map)
            bookmark_refs = self._handle_bookmarks(
                cloned_element, source_block_element, source_part, target_part
            )
        except BaseException:
            self._rollback(target_package, added_rels, added_parts, previous_image_parts)
            raise

        return cloned_element, BlockCopyResult(
            tuple(realized_rels), tuple(realized_parts), tuple(bookmark_refs)
        )

    def _rollback(
        self,
        target_package: Package,
        added_rels: list[tuple[Part, str]],
        added_parts: list[Part],
        previous_image_parts: list[Part],
    ) -> None:
        """Undo every target-side mutation recorded during a failed migration."""
        for host_part, rId in reversed(added_rels):
            host_part.rels.pop(rId, None)
            host_part.rels.related_parts.pop(rId, None)
        # image-parts collection is not relationship-derived, so restore it explicitly
        image_parts = target_package.image_parts
        image_parts._image_parts[:] = previous_image_parts
        added_set = set(added_parts)
        self._part_by_source = {
            key: value for key, value in self._part_by_source.items() if value not in added_set
        }
        self._merge_cache = {
            key: value for key, value in self._merge_cache.items() if value not in added_set
        }
        for part in added_parts:
            self._allocated_partnames.discard(part.partname)

    # -- relationship graph --------------------------------------------------------

    def _migrate_relationship(
        self,
        rel,
        source_rId: str,
        host_migration: _PartMigration,
        target_package: Package,
        realized_parts: list[MigratedPart],
        realized_rels: list[MigratedRelationship],
        added_rels: list[tuple[Part, str]],
        added_parts: list[Part],
    ) -> None:
        """Recreate one relationship on the host part and return via its rId map."""
        host_part = host_migration.host_part

        if rel.is_external:
            new_rId = host_part.relate_to(rel.target_ref, rel.reltype, is_external=True)
        else:
            target_copied_part = self._migrate_part(
                rel.target_part,
                target_package,
                realized_parts,
                realized_rels,
                added_rels,
                added_parts,
            )
            new_rId = host_part.relate_to(target_copied_part, rel.reltype)

        added_rels.append((host_part, new_rId))
        host_migration.rId_map[source_rId] = new_rId
        realized_rels.append(
            MigratedRelationship(
                source_partname=host_migration.source_part.partname,
                source_rId=source_rId,
                target_rId=new_rId,
                reltype=rel.reltype,
                is_external=rel.is_external,
                target_ref=rel.target_ref,
            )
        )

    def _migrate_part(
        self,
        source_part: Part,
        target_package: Package,
        realized_parts: list[MigratedPart],
        realized_rels: list[MigratedRelationship],
        added_rels: list[tuple[Part, str]],
        added_parts: list[Part],
    ) -> Part:
        """Return the target-package copy of `source_part`, creating it on first use."""
        already_copied = self._part_by_source.get(id(source_part))
        if already_copied is not None:
            return already_copied
        # a relationship to an already-present target part (merge hit or same-package
        # reuse) still needs recording on the host, but creates no new part
        merge_hit = self._merge_cache.get(
            (source_part.content_type, hashlib.sha1(source_part.blob).hexdigest())
        )
        if (
            self._part_merge_policy is PartMergePolicy.MERGE_IDENTICAL
            and merge_hit is not None
        ):
            realized_parts.append(
                MigratedPart(
                    source_part.partname, merge_hit.partname, merge_hit.content_type, True
                )
            )
            return merge_hit

        blob_hash = hashlib.sha1(source_part.blob).hexdigest()
        merge_key = (source_part.content_type, blob_hash)

        target_part = self._clone_part(source_part, target_package)
        added_parts.append(target_part)

        # reserve the copy before recursing so relationship cycles resolve to it
        self._part_by_source[id(source_part)] = target_part
        if self._part_merge_policy is PartMergePolicy.MERGE_IDENTICAL:
            self._merge_cache.setdefault(merge_key, target_part)
        self._register_image_part(target_package, target_part)

        realized_parts.append(
            MigratedPart(
                source_part.partname, target_part.partname, target_part.content_type, False
            )
        )

        if isinstance(target_part, XmlPart):
            migration = _PartMigration(source_part=source_part, host_part=target_part)
            for source_rId, rel in source_part.rels.items():
                self._migrate_relationship(
                    rel,
                    source_rId,
                    migration,
                    target_package,
                    realized_parts,
                    realized_rels,
                    added_rels,
                    added_parts,
                )
            self._rewrite_rids(target_part.element, migration.rId_map)

        return target_part

    def _clone_part(self, source_part: Part, target_package: Package) -> Part:
        """Create a fresh part of the same type and payload in the target package."""
        partname = self._next_partname(source_part.partname, target_package)
        return source_part.__class__.load(
            partname, source_part.content_type, source_part.blob, target_package
        )

    def _next_partname(self, source_partname: PackURI, target_package: Package) -> PackURI:
        """Return an unused partname in the target package mirroring `source_partname`."""
        existing = {part.partname for part in target_package.iter_parts()}
        existing |= self._allocated_partnames
        base = source_partname.baseURI
        filename = source_partname.filename
        idx = source_partname.idx

        if idx is None:
            candidate = PackURI("%s/%s" % (base, filename))
            if candidate not in existing:
                self._allocated_partnames.add(candidate)
                return candidate
            stem = filename.rsplit(".", 1)[0]
            ext = source_partname.ext
            n = 1
            while True:
                candidate = PackURI("%s/%s%d.%s" % (base, stem, n, ext))
                if candidate not in existing:
                    self._allocated_partnames.add(candidate)
                    return candidate
                n += 1

        split_at = filename.rfind(str(idx))
        stem, suffix = filename[:split_at], filename[split_at + len(str(idx)):]
        n = idx
        while True:
            candidate = PackURI("%s/%s%d%s" % (base, stem, n, suffix))
            if candidate not in existing:
                self._allocated_partnames.add(candidate)
                return candidate
            n += 1

    # -- bookmarks -----------------------------------------------------------------

    def _handle_bookmarks(
        self,
        cloned_element: BaseOxmlElement,
        source_block_element: BaseOxmlElement,
        source_part: StoryPart,
        target_part: StoryPart,
    ) -> list[BookmarkReference]:
        """Report internal anchor references and apply the bookmark collision policy."""
        source_bookmark_names = self._bookmark_names(source_part.element)
        copied_bookmark_names = self._bookmark_names(source_block_element)
        target_bookmark_names = self._bookmark_names(target_part.element)

        anchors = [
            hyperlink.get(qn("w:anchor"))
            for hyperlink in cloned_element.iter(qn("w:hyperlink"))
            if hyperlink.get(qn("w:anchor"))
        ]

        references: list[BookmarkReference] = []
        for anchor in dict.fromkeys(anchors):
            if anchor in copied_bookmark_names or anchor in target_bookmark_names:
                status = BookmarkTargetStatus.TARGET_COPIED
            elif anchor in source_bookmark_names:
                status = BookmarkTargetStatus.TARGET_OUTSIDE_SELECTION
            else:
                status = BookmarkTargetStatus.TARGET_MISSING_IN_SOURCE
            references.append(BookmarkReference(anchor, status))

        if self._bookmark_policy is BookmarkPolicy.RENAME_ON_COLLISION:
            self._deduplicate_bookmarks(
                cloned_element, target_part, source_bookmark_names
            )

        return references

    def _deduplicate_bookmarks(
        self,
        cloned_element: BaseOxmlElement,
        target_part: StoryPart,
        source_bookmark_names: set[str],
    ) -> None:
        """Rename migrated bookmarks colliding with target bookmarks and fix anchors and ids."""
        existing_target_names = self._bookmark_names(target_part.element)
        copied_names = self._bookmark_names(cloned_element)
        # every name already taken in the final story, so fresh names never collide
        taken_names = set(existing_target_names) | set(copied_names)
        id_attr = qn("w:id")
        name_attr = qn("w:name")

        # -- phase 1: rename copied bookmarks whose name already exists in target ----
        rename: dict[str, str] = {}
        for bookmark in cloned_element.iter(qn("w:bookmarkStart")):
            name = bookmark.get(name_attr)
            if not name or name not in existing_target_names:
                continue
            new_name = self._unique_bookmark_name(name, taken_names)
            taken_names.add(new_name)
            rename[name] = new_name
            bookmark.set(name_attr, new_name)

        # -- phase 2: rewrite anchors so they never land on an unrelated target mark -
        for hyperlink in cloned_element.iter(qn("w:hyperlink")):
            anchor = hyperlink.get(qn("w:anchor"))
            if not anchor:
                continue
            if anchor in rename:
                hyperlink.set(qn("w:anchor"), rename[anchor])
            elif anchor in self._bookmark_rename:
                # a bookmark this anchor pointed at was renamed during an earlier
                # migration into the same target package; follow it
                hyperlink.set(qn("w:anchor"), self._bookmark_rename[anchor])
            elif (
                anchor in existing_target_names
                and anchor not in copied_names
                and anchor not in source_bookmark_names
            ):
                # the source document had no bookmark of this name yet the target story
                # does, so keeping the anchor would hijack an unrelated target bookmark;
                # give the reference a fresh, currently-unused anchor instead
                new_name = self._unique_bookmark_name(anchor, taken_names)
                taken_names.add(new_name)
                hyperlink.set(qn("w:anchor"), new_name)

        self._bookmark_rename.update(rename)

        # -- resolve numeric bookmark-id collisions with the target story -------------
        target_ids = self._bookmark_ids(target_part.element)
        id_remap: dict[str, str] = {}

        def next_id() -> str:
            n = (max((int(value) for value in target_ids), default=0) + 1)
            while str(n) in target_ids:
                n += 1
            target_ids.add(str(n))
            return str(n)

        for bookmark in list(cloned_element.iter(qn("w:bookmarkStart"))):
            old_id = bookmark.get(id_attr)
            if old_id is None or old_id not in target_ids:
                if old_id is not None:
                    target_ids.add(old_id)
                continue
            new_id = next_id()
            id_remap[old_id] = new_id
            bookmark.set(id_attr, new_id)

        if id_remap:
            for marker in cloned_element.iter(qn("w:bookmarkEnd")):
                old_id = marker.get(id_attr)
                if old_id in id_remap:
                    marker.set(id_attr, id_remap[old_id])

    @staticmethod
    def _unique_bookmark_name(name: str, taken: set[str]) -> str:
        if name not in taken:
            return name
        n = 1
        while True:
            candidate = "%s_%d" % (name, n)
            if candidate not in taken:
                return candidate
            n += 1

    @staticmethod
    def _bookmark_names(element: _Element) -> set[str]:
        name_attr = qn("w:name")
        return {
            bookmark.get(name_attr)
            for bookmark in element.iter(qn("w:bookmarkStart"))
            if bookmark.get(name_attr)
        }

    @staticmethod
    def _bookmark_ids(element: _Element) -> set[str]:
        id_attr = qn("w:id")
        return {
            bookmark.get(id_attr)
            for bookmark in element.iter(qn("w:bookmarkStart"))
            if bookmark.get(id_attr) is not None
        }

    # -- XML helpers ---------------------------------------------------------------

    def _referenced_rIds(
        self, element: BaseOxmlElement
    ) -> list[tuple[BaseOxmlElement, str]]:
        refs: list[tuple[BaseOxmlElement, str]] = []
        for descendant in element.iter():
            for attr in _R_ID_ATTRS:
                value = descendant.get(attr)
                if value:
                    refs.append((descendant, value))
        return refs

    def _rewrite_rids(self, element: BaseOxmlElement, rId_map: dict[str, str]) -> None:
        for descendant in element.iter():
            for attr in _R_ID_ATTRS:
                old = descendant.get(attr)
                if old and old in rId_map:
                    descendant.set(attr, rId_map[old])

    def _register_image_part(self, target_package: Package, part: Part) -> None:
        from docx.parts.image import ImagePart

        if isinstance(part, ImagePart) and part not in target_package.image_parts:
            target_package.image_parts.append(part)
