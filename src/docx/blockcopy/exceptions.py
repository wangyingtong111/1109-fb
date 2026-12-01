"""Exceptions raised by the block-copy machinery."""

from __future__ import annotations


class BlockCopyError(Exception):
    """Base class for errors raised while migrating a block item between packages.

    Block copy is validated before the target package is mutated, so raising this
    exception leaves the target document (and therefore all of its own relationships)
    intact and readable.
    """


class RelationshipNotFoundError(BlockCopyError):
    """Raised when copied XML references an rId that is not registered on its source
    part.

    A block subtree can legitimately reference many relationships, but every referenced
    rId must have a matching entry in the source part's relationship collection. The
    error message records both the originating source part and the element holding the
    dangling reference so the problem can be located precisely.
    """

    def __init__(self, source_partname: str, rId: str, element_tag: str):
        self.source_partname = source_partname
        self.rId = rId
        self.element_tag = element_tag
        super().__init__(
            "relationship '%s' referenced by <%s> is not registered on source part "
            "'%s'" % (rId, element_tag, source_partname)
        )
