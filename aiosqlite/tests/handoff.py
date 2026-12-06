import sqlite3
from unittest import IsolatedAsyncioTestCase

import aiosqlite


class CursorHandoffTest(IsolatedAsyncioTestCase):
    async def test_handoff_between_fetchone_and_chunk_iteration(self):
        calls = []

        def record_value(value):
            calls.append(value)
            return value * 10

        async with aiosqlite.connect(":memory:", iter_chunk_size=3) as db:
            await db.create_function("record_value", 1, record_value)
            await db.execute("create table items (id integer primary key)")
            await db.executemany(
                "insert into items (id) values (?)",
                [(1,), (2,), (3,), (4,)],
            )
            await db.commit()

            cursor = await db.execute(
                "select id, record_value(id) as computed "
                "from items order by id"
            )
            iterator = cursor.__aiter__()
            first = await iterator.__anext__()
            self.assertEqual(tuple(first), (1, 10))

            successor = cursor.handoff(iterator)
            await iterator.aclose()

            self.assertFalse(cursor.is_owner)
            self.assertTrue(successor.is_owner)
            self.assertIs(cursor.current_owner, successor)

            second = await successor.fetchone()
            third = await successor.fetchone()
            self.assertEqual(tuple(second), (2, 20))
            self.assertEqual(tuple(third), (3, 30))

            remaining = []
            async for row in successor:
                remaining.append(tuple(row))

            self.assertEqual(remaining, [(4, 40)])
            self.assertEqual(calls, [1, 2, 3, 4])

            self.assertFalse(cursor.closed)
            self.assertFalse(successor.closed)

            await cursor.close()
            self.assertTrue(cursor.closed)
            self.assertFalse(successor.closed)
            self.assertFalse(cursor.owns_cursor)
            self.assertTrue(successor.owns_cursor)

            await successor.close()
            self.assertTrue(successor.closed)
            self.assertTrue(cursor.closed)
            self.assertFalse(successor.owns_cursor)

            await successor.close()
            await cursor.close()

    async def test_handoff_preserves_materialized_chunk_factory_boundary(self):
        factory_events = []

        def old_factory(cursor, row):
            factory_events.append(("old", row[0]))
            return {"id": row[0], "factory": "old"}

        def new_factory(cursor, row):
            factory_events.append(("new", row[0]))
            return {"id": row[0], "factory": "new"}

        async with aiosqlite.connect(":memory:", iter_chunk_size=3) as db:
            await db.execute("create table factory_items (id integer primary key)")
            await db.executemany(
                "insert into factory_items (id) values (?)",
                [(1,), (2,), (3,), (4,)],
            )
            await db.commit()

            cursor = await db.execute("select id from factory_items order by id")
            cursor.row_factory = old_factory

            iterator = cursor.__aiter__()
            first = await iterator.__anext__()
            self.assertEqual(first, {"id": 1, "factory": "old"})

            successor = cursor.transfer()
            successor.row_factory = new_factory

            self.assertEqual(
                await successor.fetchone(),
                {"id": 2, "factory": "old"},
            )
            self.assertEqual(
                await successor.fetchone(),
                {"id": 3, "factory": "old"},
            )
            self.assertEqual(
                [row async for row in successor],
                [{"id": 4, "factory": "new"}],
            )
            self.assertEqual(
                factory_events,
                [("old", 1), ("old", 2), ("old", 3), ("new", 4)],
            )

            await successor.close()

    async def test_awaited_handoff_and_fetchmany_consume_buffer_first(self):
        async with aiosqlite.connect(":memory:", iter_chunk_size=3) as db:
            await db.execute("create table chunk_items (id integer primary key)")
            await db.executemany(
                "insert into chunk_items (id) values (?)",
                [(1,), (2,), (3,), (4,)],
            )
            await db.commit()

            cursor = await db.execute("select id from chunk_items order by id")
            iterator = cursor.__aiter__()
            first = await iterator.__anext__()
            self.assertEqual(first[0], 1)

            successor = await cursor.hand_off()
            self.assertIsInstance(successor, aiosqlite.Cursor)

            with self.assertRaises(sqlite3.ProgrammingError):
                cursor.handoff()

            rows = await successor.fetchmany(3)
            self.assertEqual([row[0] for row in rows], [2, 3, 4])

            await successor.close()
            await iterator.aclose()
