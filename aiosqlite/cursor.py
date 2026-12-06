# Copyright Amethyst Reese
# Licensed under the MIT license

import sqlite3
import weakref
from collections import deque
from collections.abc import AsyncIterator, Iterable
from typing import Any, Callable, Generator, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from .core import Connection


_READ_END = object()


class _CursorReadState:
    """Logical read position shared by cursors in a handoff chain."""

    __slots__ = ("chunk_size", "buffer", "resource_closed", "owner")

    def __init__(self, chunk_size: int) -> None:
        self.chunk_size = chunk_size
        self.buffer: deque[Any] = deque()
        self.resource_closed = False
        self.owner: Optional[weakref.ReferenceType] = None

    def current_owner(self) -> Optional["Cursor"]:
        return self.owner() if self.owner is not None else None


class Cursor:
    def __init__(
        self,
        conn: "Connection",
        cursor: sqlite3.Cursor,
        *,
        read_state: Optional[_CursorReadState] = None,
    ) -> None:
        self.iter_chunk_size = conn._iter_chunk_size
        self._conn = conn
        self._cursor = cursor
        self._closed = False
        self._read_state = read_state or _CursorReadState(self.iter_chunk_size)
        self.iter_chunk_size = self._read_state.chunk_size
        self._read_state.owner = weakref.ref(self)

    def __aiter__(self) -> AsyncIterator[sqlite3.Row]:
        """The cursor proxy is also an async iterator."""
        return self._fetch_chunked()

    async def _fetch_chunked(self):
        while True:
            row = await self._next_buffered_row()
            if row is _READ_END:
                return
            yield row

    def _require_owner(self) -> None:
        if self._read_state.current_owner() is not self:
            raise sqlite3.ProgrammingError(
                "this cursor no longer owns the result set; "
                "use the cursor returned by handoff()"
            )

    def _require_open(self) -> None:
        if self._closed or self._read_state.resource_closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed cursor")

    async def _next_buffered_row(self) -> Any:
        self._require_owner()
        self._require_open()

        state = self._read_state
        if state.buffer:
            return state.buffer.popleft()

        rows = list(await self.fetchmany(self.iter_chunk_size))
        state.chunk_size = self.iter_chunk_size
        if not rows:
            return _READ_END

        state.buffer.extend(rows)
        return state.buffer.popleft()

    async def _execute(self, fn, *args, **kwargs):
        """Execute the given function on the shared connection's thread."""
        return await self._conn._execute(fn, *args, **kwargs)

    async def execute(
        self, sql: str, parameters: Optional[Iterable[Any]] = None
    ) -> "Cursor":
        """Execute the given query."""
        if parameters is None:
            parameters = []
        await self._execute(self._cursor.execute, sql, parameters)
        return self

    async def executemany(
        self, sql: str, parameters: Iterable[Iterable[Any]]
    ) -> "Cursor":
        """Execute the given multiquery."""
        await self._execute(self._cursor.executemany, sql, parameters)
        return self

    async def executescript(self, sql_script: str) -> "Cursor":
        """Execute a user script."""
        await self._execute(self._cursor.executescript, sql_script)
        return self

    async def fetchone(self) -> Optional[sqlite3.Row]:
        """Fetch a single row."""
        self._require_owner()
        self._require_open()
        if self._read_state.buffer:
            return self._read_state.buffer.popleft()
        return await self._execute(self._cursor.fetchone)

    async def fetchmany(self, size: Optional[int] = None) -> Iterable[Any]:
        """Fetch up to `cursor.arraysize` number of rows."""
        self._require_owner()
        self._require_open()

        state = self._read_state
        if not state.buffer:
            args: tuple[int, ...] = ()
            if size is not None:
                args = (size,)
            return await self._execute(self._cursor.fetchmany, *args)

        wanted = self.arraysize if size is None else size
        buffered_count = min(wanted, len(state.buffer))
        rows = [state.buffer.popleft() for _ in range(buffered_count)]
        remaining = wanted - len(rows)

        if remaining > 0:
            if size is None:
                rows.extend(await self._execute(self._cursor.fetchmany))
            else:
                rows.extend(
                    await self._execute(self._cursor.fetchmany, remaining)
                )

        return rows

    async def fetchall(self) -> Iterable[sqlite3.Row]:
        """Fetch all remaining rows."""
        self._require_owner()
        self._require_open()
        if self._read_state.buffer:
            rows = list(self._read_state.buffer)
            self._read_state.buffer.clear()
            rows.extend(await self._execute(self._cursor.fetchall))
            return rows
        return await self._execute(self._cursor.fetchall)

    async def close(self) -> None:
        """Close the cursor."""
        state = self._read_state
        if self._closed:
            return

        if state.current_owner() is not self:
            self._closed = True
            return

        try:
            await self._execute(self._cursor.close)
        finally:
            self._closed = True
            state.resource_closed = True

    def handoff(
        self, iterator: Optional[AsyncIterator[Any]] = None
    ) -> "Cursor":
        """
        Transfer the remaining result set to a new owning cursor.

        Rows already materialized in the current chunk stay in the shared
        read state and are delivered once. The SQL statement is not executed
        again. The returned cursor supports ``fetchone``, ``fetchmany``, and
        async iteration.
        """
        state = self._read_state
        if self._closed or state.resource_closed:
            raise sqlite3.ProgrammingError("Cannot hand off a closed cursor")
        if state.current_owner() is not self:
            raise sqlite3.ProgrammingError(
                "Cursor ownership was already transferred"
            )

        successor = _HandoffCursor(
            self._conn,
            self._cursor,
            read_state=state,
        )
        successor.iter_chunk_size = self.iter_chunk_size
        state.chunk_size = self.iter_chunk_size
        state.owner = weakref.ref(successor)
        return successor

    transfer = handoff
    hand_off = handoff

    @property
    def closed(self) -> bool:
        """Whether this proxy or the shared SQLite cursor is closed."""
        return self._closed or self._read_state.resource_closed

    @property
    def is_owner(self) -> bool:
        """Whether this cursor currently owns the shared result set."""
        return self._read_state.current_owner() is self

    @property
    def owns_cursor(self) -> bool:
        """Whether this cursor owns an open shared result set."""
        return self.is_owner and not self.closed

    @property
    def current_owner(self) -> Optional["Cursor"]:
        """The cursor currently designated as the result-set owner."""
        return self._read_state.current_owner()

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    @property
    def lastrowid(self) -> Optional[int]:
        return self._cursor.lastrowid

    @property
    def arraysize(self) -> int:
        return self._cursor.arraysize

    @arraysize.setter
    def arraysize(self, value: int) -> None:
        self._cursor.arraysize = value

    @property
    def description(self) -> tuple[tuple[str, None, None, None, None, None, None], ...]:
        return self._cursor.description

    @property
    def row_factory(self) -> Optional[Callable[[sqlite3.Cursor, sqlite3.Row], object]]:
        return self._cursor.row_factory

    @row_factory.setter
    def row_factory(self, factory: Optional[type]) -> None:
        self._cursor.row_factory = factory

    @property
    def connection(self) -> sqlite3.Connection:
        return self._cursor.connection

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()


class _HandoffCursor(Cursor):
    """Cursor returned by handoff; also supports ``await cursor.handoff()``."""

    __slots__ = ()

    def __await__(self) -> Generator[Any, None, "Cursor"]:
        yield
        return self
