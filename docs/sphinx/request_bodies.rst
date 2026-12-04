Request Bodies and Send Receipts
=================================

.. py:currentmodule:: elastic_transport

Calls that send a batch of records from a stream (for example an NDJSON
``_bulk`` body) need to know whether the request actually started being
delivered before a connection failure.  Serializing the body once to bytes is
not the same as the connection accepting those bytes: a server may close the
connection before reading any content, or after the first chunk.

Plain ``bytes`` bodies and ordinary JSON/NDJSON values keep working exactly as
before; they are serialized by the configured serializer and retried with the
historical connection-error rules.  For one-pass batch sources, pass a
:class:`RequestBody` and choose a :class:`RetryPolicy`.

.. autoclass:: RequestBody
   :members:

.. autoclass:: SendReceipt
   :members:

.. autoclass:: SendPhase
   :members:

.. autoclass:: RetryPolicy
   :members:

Retry semantics
---------------

``RetryPolicy.AUTO`` (the default) keeps the historical retry behavior for
plain bytes and legacy nodes, but a connection error that carries definitive
send progress -- a receipt showing blocks/bytes already accepted, or a
structured ``accepted`` byte count on the raised error -- is terminal: the
error is returned to the caller together with the :class:`SendReceipt` that
records the delivered prefix and the original connection error chain.

``RetryPolicy.NOT_STARTED`` retries only when delivery is confirmed not to
have started (zero accepted bytes/chunks, or an explicit ``accepted=0``
report).  When progress is indeterminate the transport returns a conservative
terminal result with a :attr:`SendPhase.UNKNOWN` receipt instead of guessing
from the exception message.

``RetryPolicy.CONNECTION`` restores the legacy strategy: connection errors
drive retries regardless of send stage.  The source must allow replay for a
streamed body so the retry sends the same batch again.

Example
-------

.. code-block:: python

    from elastic_transport import (
        ConnectionError,
        RequestBody,
        RetryPolicy,
        Transport,
    )

    def records():
        for item in batch:
            yield item

    body = RequestBody.records(records(), mimetype="application/x-ndjson")

    try:
        response = transport.perform_request(
            "POST",
            "/_bulk",
            body=body,
            headers={"content-type": "application/x-ndjson"},
            max_retries=2,
            retry_policy=RetryPolicy.NOT_STARTED,
        )
    except ConnectionError as error:
        receipt = error.send_receipt
        if receipt is not None and receipt.started:
            # The first chunks were already delivered; decide whether to
            # resend the batch at a higher level.
            delivered = receipt.delivered_range
        raise

The blocks recorded by the receipt are collected through a tee while the
source is read for the actual send; the source is never iterated a second time
to build the receipt.
