"""Version-compatible structured entry point for heterogeneous tuple receipts.

Branch offices report positional check receipts whose schemas evolve: an old
schema only declares the first slots while newer messages append extensions.
This package keeps the declared, business-typed slots usable while retaining
every extra element with its physical position and source, and records every
ingest attempt (including failures) in a ledger keyed by business record id.

Typical use::

    from cattrs import Converter
    from cattrs.receipts import ReceiptBook, ReceiptSchema, Field

    book = ReceiptBook(Converter())
    legacy = ReceiptSchema(
        "checks", 1, tuple[int, str], (Field(0, "quantity", int), Field(1, "status", str))
    )
    book.register(legacy)

    receipt = book.ingest(["7", "ok", {"review": "A"}, None], legacy)
    receipt.set("quantity", 8)
    book.export(receipt)  # (8, "ok", {"review": "A"}, None)
"""

from __future__ import annotations

from ._errors import (
    ReceiptError,
    ReceiptIngestError,
    ReceiptValidationError,
)
from ._receipt import LedgerEntry, ReceiptBook, StructuredReceipt
from ._schema import OPTIONAL, Field, PositionError, ReceiptSchema
from ._sources import Extension, ProvenanceEntry, SourceRef

__all__ = [
    "Extension",
    "Field",
    "LedgerEntry",
    "OPTIONAL",
    "PositionError",
    "ProvenanceEntry",
    "ReceiptBook",
    "ReceiptError",
    "ReceiptIngestError",
    "ReceiptSchema",
    "ReceiptValidationError",
    "SourceRef",
    "StructuredReceipt",
]
