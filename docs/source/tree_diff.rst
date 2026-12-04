Stable tree diffs
=================

.. module:: treebeard.diff

Two snapshots of a catalogue are usually exported with
:meth:`~treebeard.models.NodeManager.dump_bulk` and stored for later review.
Comparing those exports through Treebeard's internal materialized paths is
fragile: inserting one sibling at the front of a list shifts the stored
position of every following node, so a naive comparison reports spurious
moves and deletions for nodes that never changed.

:mod:`treebeard.diff` compares two nested ``dump_bulk`` exports through a
business-declared **permanent id** instead. The original dumps are not
modified; a flat, ordered view is derived internally and discarded once the
report is built.

Declare the permanent id on every node's ``data`` mapping (the entry itself
is checked as a fallback). The field name is configurable:

.. code-block:: python

    from treebeard.diff import diff_dumps

    old_dump = MyNode.objects.dump_bulk()
    # ... the catalogue is edited, another export is stored ...
    new_dump = MyNode.objects.dump_bulk()

    report = diff_dumps(old_dump, new_dump, id_field="ref")

The returned :class:`TreeDiff` is keyed by the permanent id, so the view
layer can locate each entry by the original clause number even when the
business name or the stored path changed.

Change kinds
------------

Each :class:`NodeChange` carries one or more :class:`ChangeKind` values:

``added``
    A permanent id that only exists in the new dump. Its
    :class:`Position` records the parent and the permanent ids of the
    surrounding siblings, so the relative insertion point is available
    without relying on indexes that shift on every edit.

``removed``
    A permanent id that only exists in the old dump; a genuine deletion
    rather than a re-numbered path.

``attributes``
    The node kept its place, but one or more ``data`` fields changed. The
    old and new value of each changed field are included. Renaming a node
    while keeping the same permanent id falls here, so the clause is still
    recognized as the original item.

``parent_changed``
    The node moved under a different parent. Moving a whole branch reports
    the parent change on the branch root only.

``reordered``
    The node's order among its siblings genuinely changed. Nodes that were
    merely pushed by an insertion or deletion next to them stay quiet,
    because their relative order against the other permanent siblings is
    unchanged.

``carried``
    The node did not move on its own; an ancestor's
    ``parent_changed`` move carried it. ``carried_by`` names that ancestor
    so a reviewer can explain which clauses only followed the move.

``uncomparable``
    The node sits under a root that only exists on one side of the
    comparison, so the two locations cannot be matched directly.

Ambiguity and review
--------------------

Sibling order is resolved with a longest-common-subsequence analysis of the
permanent ids. When more than one edit explains a new ordering (for example
a parallel revision moves a node while another revision inserts a sibling at
its old slot), the affected entries are returned with ``needs_review`` set
and a human-readable reason, instead of silently re-matching different
branches to produce the smallest possible diff.

Conflicts and limited coverage
------------------------------

* If a permanent id appears more than once inside a single dump,
  :class:`~treebeard.exceptions.DuplicatePermanentId` is raised and the diff
  is refused: node identity is ambiguous, so no report can be trusted.
* Nodes without a permanent id cannot be matched across dumps. They are
  listed in ``TreeDiff.unkeyed`` with their snapshot path, the overall report
  is flagged for review, and a warning explains that only the keyed nodes
  support full comparisons.
* When the two dumps do not share the same roots, ``TreeDiff.unmatched_roots``
  names the roots that only exist on one side and the affected subtrees are
  reported as ``uncomparable`` rather than as adds/removes.

The original snapshot path of every keyed node remains available through
``TreeDiff.paths`` on both the ``old`` and ``new`` sides.

Reference
---------

.. autoclass:: ChangeKind
   :members:
.. autoclass:: Position
   :members:
.. autoclass:: NodeChange
   :members:
.. autoclass:: TreeDiff
   :members:
.. autofunction:: diff_dumps
.. autofunction:: flatten_dump
