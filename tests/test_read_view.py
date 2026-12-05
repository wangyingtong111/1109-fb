import os
import threading
import unittest

from sqlitedict import SqliteDict, SqliteDictReadViewError

from accessories import norm_file


class SqliteDictReadViewTest(unittest.TestCase):
    def setUp(self):
        self.fname = norm_file('tests/db/sqlitedict-read-view.sqlite')
        self._remove_db_files()

    def tearDown(self):
        self._remove_db_files()

    def _remove_db_files(self):
        for suffix in ('', '-wal', '-shm'):
            try:
                os.remove(self.fname + suffix)
            except OSError:
                pass

    def test_held_view_keeps_snapshot_while_writer_commits(self):
        db = SqliteDict(self.fname, autocommit=True)
        try:
            for key in 'ABC':
                db[key] = 1
            db.commit()

            view = db.read_view(page_size=1)
            try:
                self.assertEqual(view.next_page(), [('A', 1)])

                writer = SqliteDict(self.fname, autocommit=True)
                result = []

                def update_from_another_connection():
                    writer['A'] = 2
                    del writer['B']
                    writer['B'] = 3
                    writer.commit()
                    result.append(True)

                thread = threading.Thread(target=update_from_another_connection)
                thread.start()
                thread.join(5)
                self.assertFalse(thread.is_alive())
                self.assertEqual(result, [True])

                self.assertEqual(view.next_page(), [('B', 1)])
                self.assertEqual(view.next_page(), [('C', 1)])
                self.assertEqual(view.next_page(), [])
                self.assertTrue(view.closed)
            finally:
                view.close()
                writer.close()

            new_view = db.iter_pages(page_size=2)
            try:
                self.assertEqual(
                    list(new_view),
                    [[('A', 2), ('C', 1)], [('B', 3)]],
                )
            finally:
                new_view.close()
        finally:
            db.close()

    def test_simple_iteration_keeps_using_plain_iterator(self):
        db = SqliteDict(self.fname, autocommit=True)
        try:
            items = db.items()
            self.assertTrue(hasattr(items, '__iter__'))
            self.assertFalse(hasattr(items, 'next_page'))

            db['A'] = 1
            db['B'] = 1
            db['A'] = 2
            self.assertEqual(list(db.items()), [('B', 1), ('A', 2)])

            paged = db.items(page_size=1)
            self.assertEqual(paged.next_page(), [('A', 2)])
            self.assertEqual(paged.next_page(), [('B', 1)])
            paged.close()
        finally:
            db.close()

    def test_closed_view_reports_reason_without_falling_back(self):
        db = SqliteDict(self.fname, autocommit=True)
        try:
            db.update(A=1, B=1, C=1)
            view = db.read_view(page_size=1)
            self.assertEqual(view.next_page(), [('A', 1)])
            view.conn.close()

            with self.assertRaises(SqliteDictReadViewError) as caught:
                view.next_page()
            self.assertIn('cannot restore held read view', str(caught.exception))
            self.assertIsNotNone(caught.exception.cause)
        finally:
            view.close()
            db.close()

    def test_in_memory_view(self):
        with SqliteDict(filename=':memory:', autocommit=True) as db:
            db.update(A=1, B=1, C=1)
            view = db.read_view(page_size=2)
            try:
                self.assertEqual(list(view), [[('A', 1), ('B', 1)], [('C', 1)]])
            finally:
                view.close()


if __name__ == '__main__':
    unittest.main()
