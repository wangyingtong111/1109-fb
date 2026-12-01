# pyright: reportImportCycles=false

"""Block item container, used by body, cell, header, etc.

Block level items are things like paragraph and table, although there are a few other
specialized ones like structured document tags.
"""

from __future__ import annotations

from weakref import WeakKeyDictionary

from typing import TYPE_CHECKING, Iterator

from typing_extensions import TypeAlias

from docx.blockcopy.engine import BlockMigrator
from docx.blockcopy.policy import BookmarkPolicy, PartMergePolicy
from docx.blockcopy.result import BlockCopyResult
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.shared import StoryChild
from docx.text.paragraph import Paragraph

if TYPE_CHECKING:
    import docx.types as t
    from docx.oxml.comments import CT_Comment
    from docx.oxml.document import CT_Body
    from docx.oxml.xmlchemy import BaseOxmlElement
    from docx.oxml.section import CT_HdrFtr
    from docx.oxml.table import CT_Tc
    from docx.parts.story import StoryPart
    from docx.shared import Length
    from docx.styles.style import ParagraphStyle
    from docx.table import Table

BlockItemElement: TypeAlias = "CT_Body | CT_Comment | CT_HdrFtr | CT_Tc"

#: target package -> the migrator currently serving it, allowing dedup state (and
#: bookmark renames) to persist across successive add_block() calls into one document
_migrators: "WeakKeyDictionary[object, BlockMigrator]" = WeakKeyDictionary()


class BlockItemContainer(StoryChild):
    """Base class for proxy objects that can contain block items.

    These containers include _Body, _Cell, header, footer, footnote, endnote, comment,
    and text box objects. Provides the shared functionality to add a block item like a
    paragraph or table.
    """

    def __init__(self, element: BlockItemElement, parent: t.ProvidesStoryPart):
        super(BlockItemContainer, self).__init__(parent)
        self._element = element

    def add_paragraph(self, text: str = "", style: str | ParagraphStyle | None = None) -> Paragraph:
        """Return paragraph newly added to the end of the content in this container.

        The paragraph has `text` in a single run if present, and is given paragraph
        style `style`.

        If `style` is |None|, no paragraph style is applied, which has the same effect
        as applying the 'Normal' style.
        """
        paragraph = self._add_paragraph()
        if text:
            paragraph.add_run(text)
        if style is not None:
            paragraph.style = style
        return paragraph

    def add_table(self, rows: int, cols: int, width: Length) -> Table:
        """Return table of `width` having `rows` rows and `cols` columns.

        The table is appended appended at the end of the content in this container.

        `width` is evenly distributed between the table columns.
        """
        from docx.table import Table

        tbl = CT_Tbl.new_tbl(rows, cols, width)
        self._element._insert_tbl(tbl)  # pyright: ignore[reportPrivateUsage]
        return Table(tbl, self)

    def add_block(
        self,
        source_block: Paragraph | Table | BaseOxmlElement,
        source_part: t.ProvidesStoryPart | None = None,
        part_merge_policy: PartMergePolicy = PartMergePolicy.DUPLICATE,
        bookmark_policy: BookmarkPolicy = BookmarkPolicy.RENAME_ON_COLLISION,
    ) -> tuple[Paragraph | Table, BlockCopyResult]:
        """Migrate a block item from another document into this container.

        Unlike the element-by-element writers (:meth:`add_paragraph`, :meth:`add_table`),
        this performs a fidelity-preserving migration: the source block's XML subtree is
        copied verbatim and every relationship it references (external hyperlinks,
        embedded images and any other linked parts) is recreated in this package under
        fresh rIds. The original relationship targets travel with the copy, so an rId
        shared by name between two documents never resolves to the wrong target.

        `source_block` is either a |Paragraph|/|Table| proxy or the underlying
        `w:p`/`w:tbl` element. When a proxy is passed, `source_part` is taken from it and
        need not be supplied; when a bare element is passed, `source_part` (the story
        part that contains it) is required.

        `part_merge_policy` decides whether identical source parts are merged into a
        single target part or always duplicated; `bookmark_policy` controls how bookmark
        name collisions are resolved. The returned |BlockCopyResult| audits every
        remapped relationship, migrated part and internal bookmark reference.

        Only parts reachable from the copied block are brought into this package; the
        rest of the source document is never written out. Validation runs before any
        mutation, so an error leaves this document and its existing links untouched.
        """
        from docx.table import Table

        source_element, story_part = self._resolve_source_block(source_block, source_part)

        migrator = self._get_migrator(part_merge_policy, bookmark_policy)
        migrated_element, result = migrator.migrate_block(
            source_element, story_part, self.part
        )

        self._element.insert_element_before(migrated_element, "w:sectPr")

        block = (
            Paragraph(migrated_element, self)
            if isinstance(migrated_element, CT_P)
            else Table(migrated_element, self)
        )
        return block, result

    def _resolve_source_block(
        self,
        source_block: Paragraph | Table | BaseOxmlElement,
        source_part: t.ProvidesStoryPart | None,
    ) -> tuple[BaseOxmlElement, StoryPart]:
        """Return (block element, story part) for a proxy or bare element argument."""
        if isinstance(source_block, Paragraph):
            return source_block._p, source_block.part

        from docx.table import Table

        if isinstance(source_block, Table):
            return source_block._tbl, source_block.part

        if source_part is None:
            raise ValueError(
                "source_part is required when source_block is a bare XML element"
            )
        return source_block, source_part.part

    def _get_migrator(
        self, part_merge_policy: PartMergePolicy, bookmark_policy: BookmarkPolicy
    ) -> BlockMigrator:
        """Return a migrator cached on the target package.

        Caching on the package lets the merge-identical policy deduplicate parts across
        successive :meth:`add_block` calls into the same document. A policy change starts
        a fresh migrator so stale dedup decisions never leak across configurations.
        """
        package = self.part.package
        cache = _migrators.get(package)
        if (
            cache is None
            or cache.part_merge_policy is not part_merge_policy
            or cache.bookmark_policy is not bookmark_policy
        ):
            cache = BlockMigrator(
                part_merge_policy=part_merge_policy, bookmark_policy=bookmark_policy
            )
            _migrators[package] = cache
        return cache

    def iter_inner_content(self) -> Iterator[Paragraph | Table]:
        """Generate each `Paragraph` or `Table` in this container in document order."""
        from docx.table import Table

        for element in self._element.inner_content_elements:
            yield (Paragraph(element, self) if isinstance(element, CT_P) else Table(element, self))

    @property
    def paragraphs(self):
        """A list containing the paragraphs in this container, in document order.

        Read-only.
        """
        return [Paragraph(p, self) for p in self._element.p_lst]

    @property
    def tables(self):
        """A list containing the tables in this container, in document order.

        Read-only.
        """
        from docx.table import Table

        return [Table(tbl, self) for tbl in self._element.tbl_lst]

    def _add_paragraph(self):
        """Return paragraph newly added to the end of the content in this container."""
        return Paragraph(self._element.add_p(), self)
