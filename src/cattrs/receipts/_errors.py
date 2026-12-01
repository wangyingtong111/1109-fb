"""Exceptions raised by the versioned receipt entry point."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ._schema import PositionError


class ReceiptError(Exception):
    """Base class for receipt handling errors."""


class ReceiptValidationError(ReceiptError):
    """Raised when one or more declared positions fail validation.

    Failures always carry their physical position, including when a slot is
    missing entirely, so callers never have to guess which element a message
    refers to.
    """

    def __init__(self, message: str, errors: list[PositionError]) -> None:
        super().__init__(message)
        self.errors = errors

    @property
    def positions(self) -> tuple[int, ...]:
        """All failing zero-based positions, in ascending order."""
        return tuple(error.index for error in self.errors)


class ReceiptIngestError(ReceiptError):
    """Raised when an input cannot be ingested, even in compatible mode.

    The ledger entry is recorded *before* this is raised, so the business
    record id remains queryable afterwards.
    """

    def __init__(self, record_id: str, errors: list[PositionError]) -> None:
        super().__init__(f"Receipt {record_id} failed validation")
        self.record_id = record_id
        self.errors = errors

    @property
    def positions(self) -> tuple[int, ...]:
        """All failing zero-based positions, in ascending order."""
        return tuple(error.index for error in self.errors)
