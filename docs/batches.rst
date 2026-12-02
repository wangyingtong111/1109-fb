.. _batches:

Business Batch Summaries
========================

The regular :doc:`streams` show every :class:`~actstream.models.Action` row on
its own. Batch summaries add a *business* reading on top of those same actions:
the portal home shows one summary per real operation batch, and a summary can be
expanded to read every original action it contains.

Batching is explicit, never temporal. Actions are grouped by a business
``batch_key`` supplied when the batch is created. Two requests that land in the
same minute stay separate unless they declare the same key, so a confirmation
from one round can never swallow the marker and confirmation of another round.
The ordinary action queries and streams are not changed in any way; each action
keeps its own row, timestamp and query.

Creating a batch
----------------

Actions are attached in business order as ``(action, role, material_number)``
triples. The role captures the different business actors inside one round (for
example a marker and a confirmation), while the material number identifies the
material affected by the action.

.. code-block:: python

    from actstream import batches
    from actstream.models import ActionBatch

    batch = batches.create_batch(
        'round-A',
        [
            (marker_action, 'marker', 'MAT-X'),
            (confirm_action, 'confirmation', 'MAT-X'),
        ],
        title='Round A',
        cause='scheduled review round A',
        late_policy=ActionBatch.SUPPLEMENT,
    )

    # Read the summary back in deterministic business order.
    [membership.action for membership in batch.ordered_memberships()]
    batch.material_numbers()  # ['MAT-X']

Ordering inside a batch uses the explicit ``business_order`` marker only. Equal
markers are broken by the action primary key, so the result never depends on
which row the database happened to read first.

Late arrivals and the merge policy
-----------------------------------

Scheduled reports can arrive after the round was already displayed. A late
action is attached to its real batch with :func:`~actstream.batches.attach_late_action`;
it never creates a third confirmation batch and remains fully traceable through
both the batch and the ordinary action streams. Its original ``Action.timestamp``
is preserved while the membership records the separate arrival time.

Each batch declares an explicit ``late_policy``:

* ``ActionBatch.MERGE`` inserts the late action at its real business position
  using the supplied ``business_order``.
* ``ActionBatch.SUPPLEMENT`` appends it as a clearly marked supplement entry
  after the current members.

.. code-block:: python
    batches.attach_late_action(
        batch, late_action, business_order=0, role='marker',
        material_number='MAT-X',
    )

A batch referencing the same material number does not rewrite another batch's
members. Sharing a target is not a reason to merge summaries.

Immutable receipts
------------------

An archive receipt freezes the current member list and the issuance-time
ordering. Actions that arrive later update the live batch but never mutate an
issued receipt, so it can always be re-read exactly as it was signed. The receipt
also records the distinct material numbers actually affected by that batch.

.. code-block:: python
    receipt = batches.issue_receipt(batch)
    batches.read_receipt(receipt)  # actions in issuance order, forever

Cancellation and visibility
---------------------------

Cancelling a batch only flips its own ``public`` flag. The memberships, actions,
receipts and every other batch are left intact.

.. code-block:: python
    batches.set_batch_public(batch, False)

The portal home paginates by whole business batches. A page never splits a
batch and two same-minute requests with different keys always remain separate
items.

.. code-block:: python
    batches.paginate_batches(page_number=1, per_page=20)
