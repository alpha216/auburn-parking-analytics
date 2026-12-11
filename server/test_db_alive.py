"""Tests for DB liveness check and the scheduler's exit-on-lost-DB behavior.

Run: cd server && ../venv/bin/python -m unittest test_db_alive -v
"""
import unittest
from datetime import datetime
from unittest.mock import MagicMock

import psycopg2
import psycopg2.errors

from db import DB
import start


def make_db(closed=0):
    db = DB.__new__(DB)  # skip the real connection in __init__
    db.conn = MagicMock()
    db.conn.closed = closed
    return db


class IsAliveTest(unittest.TestCase):
    def test_alive_when_select_succeeds(self):
        db = make_db()
        self.assertTrue(db.is_alive())
        db.conn.rollback.assert_called_once()

    def test_dead_when_closed(self):
        db = make_db(closed=1)
        self.assertFalse(db.is_alive())
        db.conn.cursor.assert_not_called()

    def test_dead_when_query_raises_operational_error(self):
        db = make_db()
        db.conn.cursor.return_value.execute.side_effect = psycopg2.OperationalError()
        self.assertFalse(db.is_alive())

    def test_dead_when_transaction_aborted(self):
        db = make_db()
        db.conn.cursor.return_value.execute.side_effect = psycopg2.errors.InFailedSqlTransaction()
        self.assertFalse(db.is_alive())


class EnsureDbAliveTest(unittest.TestCase):
    def test_ensure_db_alive_exits_1(self):
        db = MagicMock()
        db.is_alive.return_value = False
        with self.assertRaises(SystemExit) as cm:
            start.ensure_db_alive(db)
        self.assertEqual(cm.exception.code, 1)

    def test_ensure_db_alive_passes(self):
        db = MagicMock()
        db.is_alive.return_value = True
        start.ensure_db_alive(db)  # must not raise


class HasRowsSinceTest(unittest.TestCase):
    def test_true_when_row_found(self):
        db = make_db()
        db.conn.cursor.return_value.fetchone.return_value = (1,)
        self.assertTrue(db.has_rows_since(datetime(2026, 12, 10, 19, 50)))
        db.conn.rollback.assert_called_once()

    def test_false_when_no_row(self):
        db = make_db()
        db.conn.cursor.return_value.fetchone.return_value = None
        self.assertFalse(db.has_rows_since(datetime(2026, 12, 10, 19, 50)))

    def test_false_on_error(self):
        db = make_db()
        db.conn.cursor.return_value.execute.side_effect = psycopg2.OperationalError()
        self.assertFalse(db.has_rows_since(datetime(2026, 12, 10, 19, 50)))


class InitialCrawlSlotTest(unittest.TestCase):
    NOW = start.CENTRAL_TZ.localize(datetime(2026, 12, 10, 19, 52, 30))

    def test_skips_slot_already_in_db(self):
        db = MagicMock()
        db.has_rows_since.return_value = True
        self.assertEqual(start.initial_crawl_slot(db, self.NOW), (19 * 60 + 52) // 5)
        db.has_rows_since.assert_called_once_with(
            start.CENTRAL_TZ.localize(datetime(2026, 12, 10, 19, 50)))

    def test_crawls_when_slot_empty(self):
        db = MagicMock()
        db.has_rows_since.return_value = False
        self.assertIsNone(start.initial_crawl_slot(db, self.NOW))


if __name__ == "__main__":
    unittest.main()
