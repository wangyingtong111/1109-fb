# Copyright Amethyst Reese
# Licensed under the MIT license

import asyncio
import shutil
import sqlite3
from pathlib import Path
from threading import Event
from unittest import IsolatedAsyncioTestCase

import aiosqlite

from .helpers import setup_logger


async def wait_event(event: Event) -> None:
    """Block until a threading event is set without freezing the event loop."""
    await asyncio.to_thread(event.wait, 2.0)
    if not event.is_set():
        raise AssertionError("worker never reached the expected synchronization point")


class ReceiptTest(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        setup_logger()

    def setUp(self):
        # Keep scratch data inside the working tree: some sandboxes forbid
        # deleting files created through the system temp directory.
        scratch = Path(__file__).resolve().parent / "_receipts_tmp"
        shutil.rmtree(scratch, ignore_errors=True)
        scratch.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
        self.db = scratch / "receipts.db"

    async def test_cancellation_before_and_after_sqlite_starts(self):
        async with aiosqlite.connect(self.db) as db:
            await db.execute("create table t (id integer primary key, tag text)")
            await db.commit()

            # A plain function occupying the worker thread; writes queued
            # behind it cannot have started yet.
            hold_started = Event()
            release_hold = Event()

            def hold_worker():
                hold_started.set()
                release_hold.wait(2.0)

            await db.create_function("hold_worker", 0, hold_worker)

            # A SQLite function that blocks while the insert is in progress.
            insert_entered = Event()
            release_insert = Event()

            def pause_insert():
                insert_entered.set()
                release_insert.wait(2.0)
                return "second"

            await db.create_function("pause_insert", 0, pause_insert)

            blocker = db.submit(hold_worker)
            await wait_event(hold_started)

            # First write: still queued, then its waiter is cancelled.
            first = db.submit_execute(
                "insert into t (tag) values (?)", ["first"]
            )
            first_task = asyncio.create_task(first.wait())
            await asyncio.sleep(0.05)
            self.assertEqual(first.state, aiosqlite.OperationState.QUEUED)
            first_task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first_task

            self.assertTrue(first.revoked)
            self.assertFalse(first.started)
            self.assertIsNone(first.transaction)
            with self.assertRaises(asyncio.InvalidStateError):
                first.result

            # Free the worker: the revoked write must be skipped in queue
            # order without ever entering SQLite.
            release_hold.set()
            await blocker.wait()

            # Second write: cancelled only once the SQLite function runs.
            second = db.submit_execute("insert into t (tag) values (pause_insert())")
            await wait_event(insert_entered)
            self.assertEqual(second.state, aiosqlite.OperationState.RUNNING)

            second_task = asyncio.create_task(second.wait())
            second_task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await second_task

            self.assertTrue(second.started)
            self.assertFalse(second.revoked)
            self.assertEqual(second.state, aiosqlite.OperationState.RUNNING)

            release_insert.set()
            await second.wait()
            self.assertEqual(second.state, aiosqlite.OperationState.SUCCEEDED)
            self.assertIsInstance(second.result, sqlite3.Cursor)

            # Third write: a normal insert that completes and gets committed.
            third = db.submit_execute("insert into t (tag) values (?)", ["third"])
            await third.wait()
            self.assertEqual(third.state, aiosqlite.OperationState.SUCCEEDED)

            self.assertIsNotNone(second.transaction)
            self.assertIs(third.transaction, second.transaction)
            self.assertEqual(third.transaction_id, second.transaction_id)

            await db.commit()
            self.assertTrue(second.committed)
            self.assertTrue(third.committed)
            self.assertFalse(second.rolled_back)

            # The revoked receipt stays terminal with no transaction attached.
            self.assertTrue(first.done)
            self.assertIsNone(first.committed)

        # Independent connection audit: only the last two writes are visible.
        with sqlite3.connect(self.db) as audit:
            rows = audit.execute("select tag from t order by id").fetchall()
        self.assertEqual(rows, [("second",), ("third",)])

    async def test_failed_statement_is_recorded_without_commit_signal(self):
        async with aiosqlite.connect(":memory:") as db:
            await db.execute("create table t (id integer primary key)")

            receipt = db.submit_execute("insert into missing_table values (1)")
            with self.assertRaises(sqlite3.OperationalError):
                await receipt.wait()

            self.assertEqual(receipt.state, aiosqlite.OperationState.FAILED)
            self.assertTrue(receipt.started)
            self.assertIsInstance(receipt.exception, sqlite3.OperationalError)
            with self.assertRaises(asyncio.InvalidStateError):
                receipt.result

    async def test_revoked_receipt_leaves_no_unretrieved_exception(self):
        async with aiosqlite.connect(":memory:") as db:
            await db.execute("create table t (id integer primary key)")

            hold_started = Event()
            release_hold = Event()

            def hold_worker():
                hold_started.set()
                release_hold.wait(2.0)

            await db.create_function("hold_worker", 0, hold_worker)
            blocker = db.submit(hold_worker)
            await wait_event(hold_started)

            # Revoke without ever awaiting the receipt, then let the queue
            # drain. The internal future must not leak an unread exception.
            receipt = db.submit_execute("insert into t (id) values (1)")
            receipt._cancel()
            self.assertTrue(receipt.revoked)

            release_hold.set()
            await blocker.wait()
            await asyncio.sleep(0.05)
            self.assertTrue(receipt.done)
            self.assertIsInstance(receipt.exception, asyncio.CancelledError)

    async def test_successful_receipt_exposes_cursor_result(self):
        async with aiosqlite.connect(":memory:") as db:
            await db.execute("create table t (id integer primary key)")

            receipt = db.submit_execute("insert into t (id) values (?)", [42])
            await receipt.wait()

            self.assertEqual(receipt.state, aiosqlite.OperationState.SUCCEEDED)
            self.assertEqual(receipt.result.lastrowid, 42)
            self.assertIsNotNone(receipt.transaction)

            await db.rollback()
            self.assertTrue(receipt.rolled_back)
            self.assertFalse(receipt.committed)
