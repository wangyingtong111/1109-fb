# Copyright Amethyst Reese
# Licensed under the MIT license

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

import aiosqlite
from .helpers import setup_logger


class InnerError(Exception):
    pass


class ValidationError(Exception):
    pass


class TransactionTest(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        setup_logger()

    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.db = Path(td.name).resolve() / "test.db"

    async def test_transaction_commit(self):
        async with aiosqlite.connect(self.db) as db:
            await db.execute("create table tx_commit (name text)")
            await db.commit()

            async with db.transaction() as tx:
                self.assertTrue(tx.active)
                await db.execute("insert into tx_commit values ('A')")

            self.assertFalse(tx.active)
            cursor = await db.execute("select name from tx_commit")
            self.assertEqual(await cursor.fetchall(), [("A",)])

    async def test_transaction_rollback_on_error(self):
        async with aiosqlite.connect(self.db) as db:
            await db.execute("create table tx_rollback (name text)")
            await db.commit()

            with self.assertRaises(ValidationError):
                async with db.transaction():
                    await db.execute("insert into tx_rollback values ('A')")
                    raise ValidationError("nope")

            cursor = await db.execute("select name from tx_rollback")
            self.assertEqual(await cursor.fetchall(), [])

    async def test_transaction_nested_inner_failure(self):
        async with aiosqlite.connect(self.db) as db:
            await db.execute("create table tx_nested (name text)")
            await db.commit()

            async with db.transaction():
                await db.execute("insert into tx_nested values ('outer1')")
                with self.assertRaises(InnerError):
                    async with db.transaction():
                        await db.execute("insert into tx_nested values ('inner')")
                        raise InnerError("inner failed")
                # outer scope is still usable after the inner rollback
                await db.execute("insert into tx_nested values ('outer2')")

            cursor = await db.execute("select name from tx_nested order by name")
            self.assertEqual(await cursor.fetchall(), [("outer1",), ("outer2",)])

    async def test_transaction_manual_commit_inside_scope_raises(self):
        async with aiosqlite.connect(self.db) as db:
            await db.execute("create table tx_manual (name text)")
            await db.commit()

            async with db.transaction():
                await db.execute("insert into tx_manual values ('A')")
                with self.assertRaises(RuntimeError):
                    await db.commit()
                with self.assertRaises(RuntimeError):
                    await db.rollback()

            # plain commit/rollback keep working without an active scope
            await db.commit()
            await db.rollback()

            cursor = await db.execute("select name from tx_manual")
            self.assertEqual(await cursor.fetchall(), [("A",)])

    async def test_transaction_waits_for_other_task_scope(self):
        async with aiosqlite.connect(self.db) as db:
            await db.execute("create table tx_wait (name text)")
            await db.commit()

            first_open = asyncio.Event()
            allow_finish = asyncio.Event()

            async def first():
                async with db.transaction():
                    await db.execute("insert into tx_wait values ('first')")
                    first_open.set()
                    await allow_finish.wait()

            async def second():
                await first_open.wait()
                async with db.transaction():
                    await db.execute("insert into tx_wait values ('second')")

            task1 = asyncio.ensure_future(first())
            task2 = asyncio.ensure_future(second())
            await first_open.wait()
            await asyncio.sleep(0.1)
            self.assertFalse(task2.done())
            allow_finish.set()
            await asyncio.gather(task1, task2)

            cursor = await db.execute("select name from tx_wait order by name")
            self.assertEqual(await cursor.fetchall(), [("first",), ("second",)])

    async def test_shared_connection_scope_rollback_defers_others(self):
        async with aiosqlite.connect(self.db) as db:
            await db.execute("create table tx_shared (name text)")
            await db.commit()

            outer_open = asyncio.Event()
            c_submitted = asyncio.Event()
            shared = {}
            results = {}

            async def outer():
                try:
                    async with db.transaction() as tx:
                        shared["tx"] = tx
                        await db.execute("insert into tx_shared values ('A')")
                        outer_open.set()
                        try:
                            async with db.transaction():
                                await db.execute("insert into tx_shared values ('B')")
                                raise InnerError("inner failed")
                        except InnerError:
                            results["inner"] = "rolled back"
                        # let the other coroutine submit its work while this
                        # scope is still open
                        await c_submitted.wait()
                        await asyncio.sleep(0.1)
                        await db.execute("insert into tx_shared values ('D')")
                        raise ValidationError("outer validation failed")
                except ValidationError:
                    results["outer"] = "rolled back"

            async def foreign():
                await outer_open.wait()
                self.assertTrue(shared["tx"].active)
                c_submitted.set()
                await db.execute("insert into tx_shared values ('C')")
                # deferred until the outer scope completed
                self.assertFalse(shared["tx"].active)
                await db.commit()
                results["foreign"] = "committed"

            await asyncio.gather(outer(), foreign())

            self.assertEqual(results["inner"], "rolled back")
            self.assertEqual(results["outer"], "rolled back")
            self.assertEqual(results["foreign"], "committed")
            self.assertFalse(shared["tx"].active)

            cursor = await db.execute("select name from tx_shared")
            # C committed alone; A, B and D were all rolled back
            self.assertEqual(await cursor.fetchall(), [("C",)])

    async def test_shared_connection_scope_commit_releases_waiters(self):
        async with aiosqlite.connect(self.db) as db:
            await db.execute("create table tx_shared2 (name text)")
            await db.commit()

            outer_open = asyncio.Event()
            c_submitted = asyncio.Event()
            results = {}

            async def outer():
                async with db.transaction():
                    await db.execute("insert into tx_shared2 values ('A')")
                    outer_open.set()
                    try:
                        async with db.transaction():
                            await db.execute("insert into tx_shared2 values ('B')")
                            raise InnerError("inner failed")
                    except InnerError:
                        results["inner"] = "rolled back"
                    await c_submitted.wait()
                    await asyncio.sleep(0.1)
                    await db.execute("insert into tx_shared2 values ('D')")
                results["outer"] = "committed"

            async def foreign():
                await outer_open.wait()
                c_submitted.set()
                await db.execute("insert into tx_shared2 values ('C')")
                await db.commit()
                results["foreign"] = "committed"

            # no second connection needed: the waiter continues on the same one
            await asyncio.gather(outer(), foreign())

            self.assertEqual(results["outer"], "committed")
            self.assertEqual(results["foreign"], "committed")

            cursor = await db.execute("select name from tx_shared2 order by name")
            self.assertEqual(
                await cursor.fetchall(), [("A",), ("C",), ("D",)]
            )

    async def test_transaction_group_query_from_waiting_caller(self):
        async with aiosqlite.connect(self.db) as db:
            await db.execute("create table tx_group (name text)")
            await db.commit()

            wrote = asyncio.Event()
            queried = asyncio.Event()
            shared = {}
            seen = {}

            async def owner():
                async with db.transaction() as tx:
                    shared["tx"] = tx
                    await db.execute("insert into tx_group values ('A')")
                    wrote.set()
                    # the owner can still read its own uncommitted rows while
                    # other callers are deferred
                    rows = await db.execute_fetchall("select name from tx_group")
                    seen["owner"] = [row[0] for row in rows]
                    await queried.wait()

            async def observer():
                # explicitly wait for the group to have written its rows
                await wrote.wait()
                rows = await shared["tx"].execute_fetchall(
                    "select name from tx_group"
                )
                seen["observer"] = [row[0] for row in rows]
                queried.set()

            await asyncio.gather(owner(), observer())

            self.assertEqual(seen["owner"], ["A"])
            self.assertEqual(seen["observer"], ["A"])

            cursor = await db.execute("select name from tx_group")
            self.assertEqual(await cursor.fetchall(), [("A",)])
