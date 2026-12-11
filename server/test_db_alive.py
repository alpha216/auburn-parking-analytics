"""Tests for DB liveness check and the scheduler's exit-on-lost-DB behavior.

Run: cd server && ../venv/bin/python -m unittest test_db_alive -v
"""
import unittest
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


if __name__ == "__main__":
    unittest.main()
