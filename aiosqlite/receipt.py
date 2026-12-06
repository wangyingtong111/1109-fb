# Copyright Amethyst Reese
# Licensed under the MIT license

"""
Retainable receipts for operations submitted to the connection worker thread.

Unlike an awaited call, a receipt survives the cancellation of the coroutine
that submitted the operation.  It records whether the work ever reached the
worker thread, whether the underlying SQLite function succeeded, and which
transaction the operation belongs to.
"""

import asyncio
from enum import Enum
from threading import Lock
from typing import Any, Optional

__all__ = ["OperationState", "TransactionRecord", "Receipt"]


class OperationState(str, Enum):
    """Lifecycle of a submitted operation."""

    QUEUED = "queued"
    RUNNING = "running"
    REVOKED = "revoked"
    SUCCEEDED = "succeeded"
    FAILED = "failed"

    @property
    def terminal(self) -> bool:
        return self in (
            OperationState.REVOKED,
            OperationState.SUCCEEDED,
            OperationState.FAILED,
        )


class TransactionRecord:
    """
    Outcome of a single transaction, shared by every receipt inside it.

    A transaction is identified by a connection-wide sequence number.  Read
    statements that run outside of a transaction report ``None``.
    """

    __slots__ = ("id", "committed", "rolled_back")

    def __init__(self, tx_id: int) -> None:
        self.id = tx_id
        self.committed = False
        self.rolled_back = False

    def __repr__(self) -> str:
        if self.committed:
            outcome = "committed"
        elif self.rolled_back:
            outcome = "rolled back"
        else:
            outcome = "open"
        return f"TransactionRecord(id={self.id}, {outcome})"


def _resolve(future: "asyncio.Future[Any]", setter: Any, value: Any) -> None:
    """Schedule a future result/exception from the worker thread."""
    if future.done():
        return
    try:
        future.get_loop().call_soon_threadsafe(setter, future, value)
    except RuntimeError:
        # The event loop is gone; there is nothing left to wake up.
        pass


def _set_result(future: "asyncio.Future[Any]", result: Any) -> None:
    if not future.done():
        future.set_result(result)


def _set_exception(future: "asyncio.Future[Any]", exc: BaseException) -> None:
    if not future.done():
        future.set_exception(exc)


def _set_and_consume_exception(
    future: "asyncio.Future[Any]", exc: BaseException
) -> None:
    if not future.done():
        future.set_exception(exc)
        # The caller observes cancellation through the receipt, so retrieve
        # the exception here to avoid an unread-future log warning.
        future.exception()


class Receipt:
    """
    Handle for an operation submitted through ``Connection.submit``.

    The receipt is created before the operation reaches the worker thread and
    keeps recording its fate even if the awaiting task is cancelled.  Awaiting
    a receipt follows the same semantics as a normal call: cancellation before
    the work starts revokes the queued operation, while cancellation once the
    SQLite function is running leaves the function in control.  Either way,
    the receipt can be inspected afterwards instead of guessing from tables.
    """

    __slots__ = (
        "_future",
        "_lock",
        "_state",
        "_result",
        "_exception",
        "_transaction",
        "sql",
        "parameters",
    )

    def __init__(
        self,
        future: "asyncio.Future[Any]",
        sql: Optional[str] = None,
        parameters: Any = None,
    ) -> None:
        self._future = future
        self._lock = Lock()
        self._state = OperationState.QUEUED
        self._result: Any = None
        self._exception: Optional[BaseException] = None
        self._transaction: Optional[TransactionRecord] = None
        self.sql = sql
        self.parameters = parameters

    def __repr__(self) -> str:
        label = f"state={self._state.value}"
        if self.sql is not None:
            label += f", sql={self.sql!r}"
        return f"Receipt({label})"

    def __await__(self) -> Any:
        return self.wait().__await__()

    async def wait(self) -> "Receipt":
        """
        Await the operation without losing the receipt on cancellation.

        Cancellation before the worker starts revokes the queued operation;
        cancellation afterwards leaves the SQLite function running.  Either
        way the receipt remains available for inspection afterwards.
        """
        try:
            await self._future
        except asyncio.CancelledError:
            self._cancel()
            raise
        finally:
            self._consume_future_exception()
        return self

    def _cancel(self) -> None:
        """Revoke the operation if the worker has not picked it up yet."""
        with self._lock:
            if self._state is not OperationState.QUEUED:
                return
            self._state = OperationState.REVOKED
        _resolve(
            self._future, _set_and_consume_exception, asyncio.CancelledError()
        )

    def _consume_future_exception(self) -> None:
        future = self._future
        if not future.done():
            return

        def consume() -> None:
            if not future.cancelled():
                future.exception()

        try:
            future.get_loop().call_soon_threadsafe(consume)
        except RuntimeError:
            pass

    def _mark_started(self) -> bool:
        """
        Move from queued to running.

        Returns ``False`` when the operation was revoked while waiting and
        must be skipped without touching SQLite.
        """
        with self._lock:
            if self._state is OperationState.REVOKED:
                return False
            self._state = OperationState.RUNNING
            return True

    def _attach_transaction(self, transaction: Optional[TransactionRecord]) -> None:
        self._transaction = transaction

    def _succeed(self, result: Any) -> None:
        with self._lock:
            self._state = OperationState.SUCCEEDED
            self._result = result
        _resolve(self._future, _set_result, result)

    def _fail(self, exc: BaseException) -> None:
        with self._lock:
            self._state = OperationState.FAILED
            self._exception = exc
        _resolve(self._future, _set_exception, exc)
        self._consume_future_exception()

    @property
    def state(self) -> OperationState:
        """Current lifecycle state of the operation."""
        return self._state

    @property
    def started(self) -> bool:
        """Whether the worker thread began executing the SQLite function."""
        return self._state in (
            OperationState.RUNNING,
            OperationState.SUCCEEDED,
            OperationState.FAILED,
        )

    @property
    def revoked(self) -> bool:
        """Whether cancellation removed the operation before it started."""
        return self._state is OperationState.REVOKED

    @property
    def done(self) -> bool:
        """Whether the operation reached a terminal state."""
        return self._state.terminal

    @property
    def result(self) -> Any:
        """Value returned by the SQLite function, once it succeeded."""
        if self._state is not OperationState.SUCCEEDED:
            raise asyncio.InvalidStateError(
                f"result is not available for state {self._state.value!r}"
            )
        return self._result

    @property
    def exception(self) -> Optional[BaseException]:
        """Exception raised by the SQLite function, if any."""
        if self._state is OperationState.REVOKED:
            return asyncio.CancelledError()
        return self._exception

    @property
    def transaction(self) -> Optional[TransactionRecord]:
        """Transaction the executed operation belongs to, if any."""
        return self._transaction

    @property
    def transaction_id(self) -> Optional[int]:
        """Sequence number of the containing transaction, if any."""
        if self._transaction is None:
            return None
        return self._transaction.id

    @property
    def committed(self) -> Optional[bool]:
        """
        Whether the containing transaction has been committed.

        Returns ``None`` for operations that never ran or ran outside of a
        transaction.
        """
        if self._transaction is None:
            return None
        return self._transaction.committed

    @property
    def rolled_back(self) -> Optional[bool]:
        """
        Whether the containing transaction has been rolled back.

        Returns ``None`` for operations that never ran or ran outside of a
        transaction.
        """
        if self._transaction is None:
            return None
        return self._transaction.rolled_back
