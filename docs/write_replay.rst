Bounded Write Replay
====================

The ordinary regblock write path treats every accepted write as a new register
access.  This is correct for a point-to-point bus, but a local link that can
lose a response may retransmit the same write.  For non-idempotent fields such
as ``wot``, ``woclr``, and other masked ``onwrite`` actions, retransmission
would repeat the field side effect.

The optional write replay layer adds a bounded transaction-identity sideband in
front of address decode.  It is disabled by default.  When disabled, the
generated module ports and normal CPU interface timing are unchanged.

Enabling the feature
--------------------

Pass the options to the exporter:

.. code-block:: python

    RegblockExporter().export(
        top_node,
        output_dir,
        cpuif_cls=PassthroughCpuif,
        write_replay=True,
        write_replay_tag_width=4,
        write_replay_generation_width=2,
    )

The command line driver also provides ``--write-replay``,
``--wr-replay-tag-width``, and ``--wr-replay-generation-width``.

``write_replay_tag_width`` determines the transaction tag width and the number
of direct-mapped tracker entries (``2 ** write_replay_tag_width``).  The tracker
does not grow with the number of completed writes.

Interface
---------

.. list-table::
   :header-rows: 1

   * - Port
     - Direction
     - Meaning
   * - ``wr_replay_tag``
     - Input
     - Transaction identity for the current write.
   * - ``wr_replay_release_valid``
     - Input
     - Pulse for one clock when the sender has definitively finished with a
       transaction and its replay history may be discarded.
   * - ``wr_replay_release_tag``
     - Input
     - Tag to release.
   * - ``wr_replay_response_valid``
     - Output
     - Qualifies the response sideband for the current write.
   * - ``wr_replay_response_tag``
     - Output
     - Tag associated with the response.
   * - ``wr_replay_response_status``
     - Output
     - Response classification code listed below.
   * - ``wr_replay_generation``
     - Output
     - Per-tag reuse generation.  It increments when a live tag is released.
   * - ``wr_replay_response_mask``
     - Output
     - Original write mask for a replay; the current mask for a new,
       conflicting, or empty-mask request.
   * - ``wr_replay_occupied``
     - Output
     - Number of currently retained tag entries.

Response codes
--------------

.. list-table::
   :header-rows: 1

   * - Code
     - Name
     - Meaning
   * - ``0``
     - ``NEW``
     - The tag is unused and the write has a nonzero mask.  The write is
       forwarded downstream once.
   * - ``1``
     - ``REPLAY``
     - The tag is retained and the address, data, and mask match the original
       transaction.  The downstream write is suppressed and the retained
       response mask and error result are returned.
   * - ``2``
     - ``CONFLICT``
     - The tag is retained but the payload differs.  The conflicting write is
       suppressed and the existing transaction is not replaced.
   * - ``3``
     - ``WRAP``
     - A previously released tag is reused.  The new write is forwarded once
       and ``wr_replay_generation`` identifies the reuse generation.
   * - ``4``
     - ``NO_EFFECT``
     - The request has an empty write mask.  No register field is changed and
       no replay entry is allocated.

Semantics
---------

A tag identifies a transaction instance.  The tracker compares the payload
only after the tag has already matched.  Two different tags with identical
address, data, and mask are independent writes and both execute.  This avoids
the incorrect behavior of deduplicating based only on the most recent address
and data.

A replay suppresses only the repeated downstream write.  It does not restore or
overwrite register state, so hardware set, clear, and toggle activity that
occurred between the original write and the replay remains visible.  The
response reports the original transaction's mask and error result, while reads
always return the current register contents.

Releasing a live tag clears its payload and decrements ``wr_replay_occupied``.
The small per-tag generation counter remains to identify legal reuse after the
identifier has wrapped.  A late copy that carries the old payload after the
tag was reused is classified as ``CONFLICT`` and is suppressed.  A release and
a same-cycle request for the same tag are treated as release followed by
reuse, so the new request executes once.

Read transactions bypass the tracker.  New writes incur no added stall or
multi-cycle latency.  The tracker has no global busy state, so delayed response
bookkeeping for one tag does not stop ordinary writes to other addresses or
tags.
