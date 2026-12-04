# Copyright Amethyst Reese
# Licensed under the MIT license

"""
Core implementation of aiosqlite proxies
"""

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Generator, Iterable
from functools import partial
from pathlib import Path
from queue import Empty, Queue, SimpleQueue
from threading import Thread
from typing import Any, Callable, Literal, Optional, Tuple, Union
from warnings import warn

from .context import contextmanager
from .cursor import Cursor

__all__ = ["connect", "Connection", "Cursor", "InsertResult", "InsertReceipt"]

AuthorizerCallback = Callable[[int, str, str, str, str], int]

LOG = logging.getLogger("aiosqlite")


IsolationLevel = Optional[Literal["DEFERRED", "IMMEDIATE", "EXCLUSIVE"]]


class InsertResult(list):
    """
    Explicit rows produced by an ``INSERT ... RETURNING`` statement.

    When the returning clause has one expression, the sequence contains the
    scalar value from each row. With multiple expressions, each item is a
    tuple of all returned values. The raw ``sqlite3.Row`` objects remain
    available through :attr:`rows`.

    An empty result is a successful statement that inserted no target rows,
    such as an ``INSERT OR IGNORE`` conflict. The result only describes the
    statement that produced it; it does not commit or roll back the
    surrounding transaction.
    """

    __slots__ = ("rows", "rowcount", "lastrowid", "returning")

    def __init__(
        self,
        rows: Iterable[sqlite3.Row],
        *,
        returning: str,
        rowcount: int = -1,
        lastrowid: Optional[int] = None,
    ) -> None:
        raw_rows = tuple(rows)
        self.rows = raw_rows
        self.rowcount = rowcount
        self.lastrowid = lastrowid
        self.returning = returning

        if raw_rows and len(raw_rows[0]) == 1:
            super().__init__(row[0] for row in raw_rows)
        else:
            super().__init__(tuple(row) for row in raw_rows)

    @property
    def keys(self) -> list:
        """The returned key values as a plain list."""
        return list(self)

    @property
    def ids(self) -> list:
        """Alias for :attr:`keys`."""
        return self.keys

    @property
    def rowids(self) -> list:
        """Alias for :attr:`keys`."""
        return self.keys


InsertReceipt = InsertResult


def set_result(fut: asyncio.Future, result: Any) -> None:
    """Set the result of a future if it hasn't been set already."""
    if not fut.done():
        fut.set_result(result)


def set_exception(fut: asyncio.Future, e: BaseException) -> None:
    """Set the exception of a future if it hasn't been set already."""
    if not fut.done():
        fut.set_exception(e)


def _insert_returning_sql(sql: str, returning: str) -> Tuple[str, bool]:
    """
    Add a returning clause to an INSERT statement, or detect an existing one.

    SQLite only accepts one statement per ``Connection.execute`` call. This
    scanner keeps semicolons, quotes, comments, and nested parentheses out of
    the decision so a trailing semicolon/comment does not turn the returning
    clause into a second statement or a comment.
    """
    length = len(sql)
    index = 0
    depth = 0
    words = []
    significant_end = 0
    last_semicolon = -1

    while index < length:
        char = sql[index]

        if char in "'\"`":
            quote = char
            index += 1
            while index < length:
                if sql[index] == quote:
                    if quote in "'\"" and index + 1 < length and sql[index + 1] == quote:
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            significant_end = index
            continue

        if char == "[":
            end = sql.find("]", index + 1)
            index = length if end < 0 else end + 1
            significant_end = index
            continue

        if char == "-" and index + 1 < length and sql[index + 1] == "-":
            end = sql.find("\n", index + 2)
            index = length if end < 0 else end + 1
            continue

        if char == "/" and index + 1 < length and sql[index + 1] == "*":
            end = sql.find("*/", index + 2)
            index = length if end < 0 else end + 2
            continue

        if char == "(":
            depth += 1
            index += 1
            significant_end = index
            continue

        if char == ")":
            depth = max(0, depth - 1)
            index += 1
            significant_end = index
            continue

        if char == ";":
            if depth == 0:
                last_semicolon = index
            index += 1
            significant_end = index
            continue

        if char.isspace():
            index += 1
            continue

        if char.isalnum() or char in "_$":
            end = index + 1
            while end < length and (sql[end].isalnum() or sql[end] in "_$"):
                end += 1
            if depth == 0:
                words.append(sql[index:end].upper())
            index = end
            significant_end = index
            continue

        index += 1
        significant_end = index

    if "RETURNING" in words:
        return sql, True

    insert_at = significant_end
    if last_semicolon >= 0 and last_semicolon == significant_end - 1:
        insert_at = last_semicolon

    return f"{sql[:insert_at]} RETURNING {returning}{sql[insert_at:]}", False


def _resolve_returning(returning: Any, flags: dict) -> Optional[str]:
    aliases = {
        "return_receipt",
        "return_receipts",
        "return_keys",
        "return_ids",
        "return_rowids",
        "return_rows",
    }
    unknown = set(flags) - aliases
    if unknown:
        name = sorted(unknown)[0]
        raise TypeError(
            f"execute_insert() got an unexpected keyword argument {name!r}"
        )

    if returning is None:
        if flags.get("return_rows"):
            return "*"
        if any(bool(value) for value in flags.values()):
            return "rowid"
        return None

    if isinstance(returning, bool):
        return "rowid" if returning else None
    if isinstance(returning, str):
        expression = returning.strip()
        if not expression:
            raise ValueError("returning expression must not be empty")
        return expression
    if isinstance(returning, (tuple, list)):
        expressions = [str(value).strip() for value in returning]
        if not expressions or any(not value for value in expressions):
            raise ValueError("returning expressions must not be empty")
        return ", ".join(expressions)
    raise TypeError("returning must be a bool, string, or sequence of strings")


_STOP_RUNNING_SENTINEL = object()
_TxQueue = SimpleQueue[tuple[Optional[asyncio.Future], Callable[[], Any]]]


def _connection_worker_thread(tx: _TxQueue):
    """
    Execute function calls on a separate thread.

    :meta private:
    """
    while True:
        # Continues running until all queue items are processed,
        # even after connection is closed (so we can finalize all
        # futures)

        future, function = tx.get()

        try:
            LOG.debug("executing %s", function)
            result = function()

            if future:
                future.get_loop().call_soon_threadsafe(set_result, future, result)
            LOG.debug("operation %s completed", function)

            if result is _STOP_RUNNING_SENTINEL:
                break

        except BaseException as e:  # noqa B036
            LOG.debug("returning exception %s", e)
            if future:
                future.get_loop().call_soon_threadsafe(set_exception, future, e)


class Connection:
    def __init__(
        self,
        connector: Callable[[], sqlite3.Connection],
        iter_chunk_size: int,
        loop: Optional[asyncio.AbstractEventLoop] = None,
    ) -> None:
        self._running = True
        self._connection: Optional[sqlite3.Connection] = None
        self._connector = connector
        self._tx: _TxQueue = SimpleQueue()
        self._iter_chunk_size = iter_chunk_size
        self._thread = Thread(target=_connection_worker_thread, args=(self._tx,))

        if loop is not None:
            warn(
                "aiosqlite.Connection no longer uses the `loop` parameter",
                DeprecationWarning,
            )

    def __del__(self):
        if self._connection is None:
            return

        warn(
            (
                f"{self!r} was deleted before being closed. "
                "Please use 'async with' or '.close()' to close the connection properly."
            ),
            ResourceWarning,
            stacklevel=1,
        )

        # Don't try to be creative here, the event loop may have already been closed.
        # Simply stop the worker thread, and let the underlying sqlite3 connection
        # be finalized by its own __del__.
        self.stop()

    def stop(self) -> Optional[asyncio.Future]:
        """Stop the background thread. Prefer `async with` or `await close()`"""
        self._running = False

        def close_and_stop():
            if self._connection is not None:
                self._connection.close()
                self._connection = None
            return _STOP_RUNNING_SENTINEL

        try:
            future = asyncio.get_event_loop().create_future()
        except Exception:
            future = None

        self._tx.put_nowait((future, close_and_stop))
        return future

    @property
    def _conn(self) -> sqlite3.Connection:
        if self._connection is None:
            raise ValueError("no active connection")

        return self._connection

    def _execute_insert(self, sql: str, parameters: Any) -> Optional[sqlite3.Row]:
        cursor = self._conn.execute(sql, parameters)
        cursor.execute("SELECT last_insert_rowid()")
        return cursor.fetchone()

    def _execute_insert_returning(
        self, sql: str, parameters: Any, returning: str
    ) -> InsertResult:
        statement, _ = _insert_returning_sql(sql, returning)
        cursor = self._conn.execute(statement, parameters)
        rows = cursor.fetchall()
        return InsertResult(
            rows,
            returning=returning,
            rowcount=cursor.rowcount,
            lastrowid=cursor.lastrowid,
        )

    def _execute_fetchall(self, sql: str, parameters: Any) -> Iterable[sqlite3.Row]:
        cursor = self._conn.execute(sql, parameters)
        return cursor.fetchall()

    async def _execute(self, fn, *args, **kwargs):
        """Queue a function with the given arguments for execution."""
        if not self._running or not self._connection:
            raise ValueError("Connection closed")

        function = partial(fn, *args, **kwargs)
        future = asyncio.get_event_loop().create_future()

        self._tx.put_nowait((future, function))

        return await future

    async def _connect(self) -> "Connection":
        """Connect to the actual sqlite database."""
        if self._connection is None:
            try:
                future = asyncio.get_event_loop().create_future()
                self._tx.put_nowait((future, self._connector))
                self._connection = await future
            except BaseException:
                self.stop()
                self._connection = None
                raise

        return self

    def __await__(self) -> Generator[Any, None, "Connection"]:
        self._thread.start()
        return self._connect().__await__()

    async def __aenter__(self) -> "Connection":
        return await self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()

    @contextmanager
    async def cursor(self) -> Cursor:
        """Create an aiosqlite cursor wrapping a sqlite3 cursor object."""
        return Cursor(self, await self._execute(self._conn.cursor))

    async def commit(self) -> None:
        """Commit the current transaction."""
        await self._execute(self._conn.commit)

    async def rollback(self) -> None:
        """Roll back the current transaction."""
        await self._execute(self._conn.rollback)

    async def close(self) -> None:
        """Complete queued queries/cursors and close the connection."""

        if self._connection is None:
            return

        try:
            await self._execute(self._conn.close)
        except Exception:
            LOG.info("exception occurred while closing connection")
            raise
        finally:
            self._connection = None
            future = self.stop()
            if future:
                await future

    @contextmanager
    async def execute(
        self, sql: str, parameters: Optional[Iterable[Any]] = None
    ) -> Cursor:
        """Helper to create a cursor and execute the given query."""
        if parameters is None:
            parameters = []
        cursor = await self._execute(self._conn.execute, sql, parameters)
        return Cursor(self, cursor)

    @contextmanager
    async def execute_insert(
        self,
        sql: str,
        parameters: Optional[Iterable[Any]] = None,
        *,
        returning: Union[None, bool, str, Iterable[str]] = None,
        **kwargs: Any,
    ) -> Union[Optional[sqlite3.Row], InsertResult]:
        """
        Helper to insert and get the last_insert_rowid.

        Pass ``returning=True`` to receive an :class:`InsertResult` containing
        the rowids of all rows actually inserted by this statement. A
        ``returning`` expression such as ``"id"`` reports that column instead,
        and a sequence of expressions reports tuples of those values. An
        ignored or otherwise empty insert produces an empty result.

        For compatibility, calls without an explicit returning result still
        return the row from ``SELECT last_insert_rowid()``. No form of this
        helper commits or rolls back; that remains the transaction owner's
        responsibility.
        """
        if parameters is None:
            parameters = []
        expression = _resolve_returning(returning, kwargs)
        if expression is None:
            return await self._execute(self._execute_insert, sql, parameters)
        return await self._execute(
            self._execute_insert_returning, sql, parameters, expression
        )

    @contextmanager
    async def execute_insert_rows(
        self,
        sql: str,
        parameters: Optional[Iterable[Any]] = None,
        *,
        returning: Union[bool, str, Iterable[str]] = "rowid",
    ) -> InsertResult:
        """Execute an INSERT and return every row produced by the statement."""
        if parameters is None:
            parameters = []
        return await self._execute(
            self._execute_insert_returning,
            sql,
            parameters,
            _resolve_returning(returning, {}),
        )

    execute_insert_receipt = execute_insert_rows
    execute_insert_receipts = execute_insert_rows
    execute_insert_returning = execute_insert_rows

    @contextmanager
    async def execute_fetchall(
        self, sql: str, parameters: Optional[Iterable[Any]] = None
    ) -> Iterable[sqlite3.Row]:
        """Helper to execute a query and return all the data."""
        if parameters is None:
            parameters = []
        return await self._execute(self._execute_fetchall, sql, parameters)

    @contextmanager
    async def executemany(
        self, sql: str, parameters: Iterable[Iterable[Any]]
    ) -> Cursor:
        """Helper to create a cursor and execute the given multiquery."""
        cursor = await self._execute(self._conn.executemany, sql, parameters)
        return Cursor(self, cursor)

    @contextmanager
    async def executescript(self, sql_script: str) -> Cursor:
        """Helper to create a cursor and execute a user script."""
        cursor = await self._execute(self._conn.executescript, sql_script)
        return Cursor(self, cursor)

    async def interrupt(self) -> None:
        """Interrupt pending queries."""
        return self._conn.interrupt()

    async def create_function(
        self, name: str, num_params: int, func: Callable, deterministic: bool = False
    ) -> None:
        """
        Create user-defined function that can be later used
        within SQL statements. Must be run within the same thread
        that query executions take place so instead of executing directly
        against the connection, we defer this to `run` function.

        If ``deterministic`` is true, the created function is marked as deterministic,
        which allows SQLite to perform additional optimizations. This flag is supported
        by SQLite 3.8.3 or higher, ``NotSupportedError`` will be raised if used with
        older versions.
        """
        await self._execute(
            self._conn.create_function,
            name,
            num_params,
            func,
            deterministic=deterministic,
        )

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction

    @property
    def isolation_level(self) -> Optional[str]:
        return self._conn.isolation_level

    @isolation_level.setter
    def isolation_level(self, value: IsolationLevel) -> None:
        self._conn.isolation_level = value

    @property
    def row_factory(self) -> Optional[type]:
        return self._conn.row_factory

    @row_factory.setter
    def row_factory(self, factory: Optional[type]) -> None:
        self._conn.row_factory = factory

    @property
    def text_factory(self) -> Callable[[bytes], Any]:
        return self._conn.text_factory

    @text_factory.setter
    def text_factory(self, factory: Callable[[bytes], Any]) -> None:
        self._conn.text_factory = factory

    @property
    def total_changes(self) -> int:
        return self._conn.total_changes

    async def enable_load_extension(self, value: bool) -> None:
        await self._execute(self._conn.enable_load_extension, value)  # type: ignore

    async def load_extension(self, path: str):
        await self._execute(self._conn.load_extension, path)  # type: ignore

    async def set_progress_handler(
        self, handler: Callable[[], Optional[int]], n: int
    ) -> None:
        await self._execute(self._conn.set_progress_handler, handler, n)

    async def set_trace_callback(self, handler: Callable) -> None:
        await self._execute(self._conn.set_trace_callback, handler)

    async def set_authorizer(
        self, authorizer_callback: Optional[AuthorizerCallback]
    ) -> None:
        """
        Set an authorizer callback to control database access.

        The authorizer callback is invoked for each SQL statement that is prepared,
        and controls whether specific operations are permitted.

        Example::

            import sqlite3

            def restrict_drops(action_code, arg1, arg2, db_name, trigger_name):
                # Deny all DROP operations
                if action_code == sqlite3.SQLITE_DROP_TABLE:
                    return sqlite3.SQLITE_DENY
                # Allow everything else
                return sqlite3.SQLITE_OK

            await conn.set_authorizer(restrict_drops)

        See ``sqlite3`` documentation for details:
        https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.set_authorizer

        :param authorizer_callback: An optional callable that receives five arguments:

            - ``action_code`` (int): The action to be authorized (e.g., ``SQLITE_READ``)
            - ``arg1`` (str): First argument, meaning depends on ``action_code``
            - ``arg2`` (str): Second argument, meaning depends on ``action_code``
            - ``db_name`` (str): Database name (e.g., ``"main"``, ``"temp"``)
            - ``trigger_name`` (str): Name of trigger or view that is doing the access,
              or ``None``

            The callback should return:

            - ``SQLITE_OK`` (0): Allow the operation
            - ``SQLITE_DENY`` (1): Deny the operation, raise ``sqlite3.DatabaseError``
            - ``SQLITE_IGNORE`` (2): Treat operation as no-op

            Pass ``None`` to remove the authorizer.
        """
        await self._execute(self._conn.set_authorizer, authorizer_callback)

    async def iterdump(self) -> AsyncIterator[str]:
        """
        Return an async iterator to dump the database in SQL text format.

        Example::

            async for line in db.iterdump():
                ...

        """
        dump_queue: Queue = Queue()

        def dumper():
            try:
                for line in self._conn.iterdump():
                    dump_queue.put_nowait(line)
                dump_queue.put_nowait(None)

            except Exception:
                LOG.exception("exception while dumping db")
                dump_queue.put_nowait(None)
                raise

        fut = self._execute(dumper)
        task = asyncio.ensure_future(fut)

        while True:
            try:
                line: Optional[str] = dump_queue.get_nowait()
                if line is None:
                    break
                yield line

            except Empty:
                if task.done():
                    LOG.warning("iterdump completed unexpectedly")
                    break

                await asyncio.sleep(0.01)

        await task

    async def backup(
        self,
        target: Union["Connection", sqlite3.Connection],
        *,
        pages: int = 0,
        progress: Optional[Callable[[int, int, int], None]] = None,
        name: str = "main",
        sleep: float = 0.250,
    ) -> None:
        """
        Make a backup of the current database to the target database.

        Takes either a standard sqlite3 or aiosqlite Connection object as the target.
        """
        if isinstance(target, Connection):
            target = target._conn

        await self._execute(
            self._conn.backup,
            target,
            pages=pages,
            progress=progress,
            name=name,
            sleep=sleep,
        )


def connect(
    database: Union[str, Path],
    *,
    iter_chunk_size=64,
    loop: Optional[asyncio.AbstractEventLoop] = None,
    **kwargs: Any,
) -> Connection:
    """Create and return a connection proxy to the sqlite database."""

    if loop is not None:
        warn(
            "aiosqlite.connect() no longer uses the `loop` parameter",
            DeprecationWarning,
        )

    def connector() -> sqlite3.Connection:
        if isinstance(database, str):
            loc = database
        elif isinstance(database, bytes):
            loc = database.decode("utf-8")
        else:
            loc = str(database)

        return sqlite3.connect(loc, **kwargs)

    return Connection(connector, iter_chunk_size)
