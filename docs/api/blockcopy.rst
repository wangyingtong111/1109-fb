.. _blockcopy_api:

Block-copy objects
==================

Fidelity-preserving migration of a block item (a paragraph or table, including any
nested content) from one document into another. Unlike building the equivalent content
element by element, a block copy carries across every OPC relationship the copied XML
references, recreating each on the destination under a fresh rId so identically named
relationships in two documents never resolve to the wrong target.

The convenient entry point is :meth:`docx.document.Document.add_block`, also available
on any block item container such as a table cell, header or footer.


|BlockMigrator| objects
-----------------------

.. autoclass:: docx.blockcopy.BlockMigrator
   :members:


|BlockCopyResult| objects
-------------------------

.. autoclass:: docx.blockcopy.BlockCopyResult
   :members:

.. autoclass:: docx.blockcopy.result.MigratedRelationship
   :members:

.. autoclass:: docx.blockcopy.result.MigratedPart
   :members:

.. autoclass:: docx.blockcopy.result.BookmarkReference
   :members:


Policies
--------

.. autoclass:: docx.blockcopy.PartMergePolicy
   :members:

.. autoclass:: docx.blockcopy.BookmarkPolicy
   :members:

.. autoclass:: docx.blockcopy.result.BookmarkTargetStatus
   :members:


Exceptions
----------

.. autoclass:: docx.blockcopy.BlockCopyError
   :members:

.. autoclass:: docx.blockcopy.RelationshipNotFoundError
   :members:
