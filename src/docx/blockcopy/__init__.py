"""Fidelity-preserving migration of block items between WordprocessingML packages.

The machinery in this package copies a block item (a paragraph or a table, including
any nested content) from a source story part into a target story part, taking care of
the OPC relationship graph that the block depends on:

* Every relationship referenced from the copied XML (hyperlinks, embedded images,
  headers, ...) is recreated on the target part under a freshly allocated rId, so the
  same rId string in two different documents never causes a target to be shared or
  confused.
* External relationships (such as hyperlinks to ``http://`` or ``file://`` targets)
  carry their original target reference across.
* Internal relationships bring the target part, and transitively the parts *that*
  part relates to, into the target package. Parts not reachable from the copied block
  are left behind in the source package.
* Whether two source parts that are byte-identical end up sharing a target part is a
  business decision, controlled by :class:`~docx.blockcopy.policy.PartMergePolicy`.
* Internal bookmark references are reported with an explicit status describing whether
  the bookmark they point at was brought across.

The convenient entry point is :meth:`docx.blkcntnr.BlockItemContainer.add_block`.
"""

from __future__ import annotations

from docx.blockcopy.engine import BlockCopyResult, BlockMigrator
from docx.blockcopy.exceptions import (
    BlockCopyError,
    RelationshipNotFoundError,
)
from docx.blockcopy.policy import BookmarkPolicy, PartMergePolicy

__all__ = [
    "BlockCopyError",
    "BlockCopyResult",
    "BlockMigrator",
    "BookmarkPolicy",
    "PartMergePolicy",
    "RelationshipNotFoundError",
]
