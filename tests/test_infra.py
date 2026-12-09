import sqlite3

import pytest

from app import db


def test_pragmas(conn):
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_transaction_rolls_back(conn):
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction(conn):
            conn.execute("INSERT INTO queues(name, prefix) VALUES ('A', 'A')")
            conn.execute("INSERT INTO queues(name, prefix) VALUES ('A', 'B')")
    assert conn.execute("SELECT COUNT(*) FROM queues").fetchone()[0] == 0


def test_error_format(client):
    r = client.get("/nope")
    assert r.status_code == 404
    assert r.json()["error"] == "not_found"
    assert client.get("/health").json() == {"status": "ok"}
    r = client.get("/", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (307, "/ui")
