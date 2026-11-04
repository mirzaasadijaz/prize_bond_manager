"""Backing up the data file (and the two ways it used to freeze the program)."""
import sqlite3
import time

import pytest

from app.db import Database

from .conftest import numbers


@pytest.fixture
def live(tmp_path):
    db = Database(tmp_path / "live.db")
    db.add_copy("A", numbers("100001-100003"), 750, "2025-01-01")
    yield db
    db.close()


def open_copy(path):
    return Database(path)


def test_a_backup_is_a_complete_consistent_copy(live, tmp_path):
    live.log("Test entry", "details")
    target = tmp_path / "backup.db"
    live.backup_to(target)
    copy = open_copy(target)
    try:
        assert copy.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert [b["number"] for b in copy.list_bonds()] == ["100001", "100002", "100003"]
        assert any(r["action"] == "Test entry" for r in copy.list_activity())
    finally:
        copy.close()


def test_a_backup_over_an_older_backup_replaces_it(live, tmp_path):
    target = tmp_path / "backup.db"
    live.backup_to(target)
    live.add_loose_bonds(numbers("500001"), 750, "2025-01-01")
    live.backup_to(target)
    copy = open_copy(target)
    try:
        assert len(copy.list_bonds()) == 4
    finally:
        copy.close()


def test_the_data_file_cannot_be_its_own_backup_and_nothing_freezes(live, tmp_path):
    started = time.monotonic()
    with pytest.raises(ValueError, match="data file the program is using"):
        live.backup_to(tmp_path / "live.db")                        # the user picked this file
    assert time.monotonic() - started < 2                           # it used to wait for ever
    assert live.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert len(live.list_bonds()) == 3


def test_the_data_file_is_recognised_through_other_spellings_of_its_path(live, tmp_path):
    (tmp_path / "sub").mkdir()
    assert live.is_data_file(tmp_path / "sub" / ".." / "live.db")
    assert not live.is_data_file(tmp_path / "other.db")             # does not exist yet
    assert not Database(":memory:").is_data_file(tmp_path / "live.db")


def test_a_backup_file_another_program_has_locked_is_given_up_on_with_a_message(live, tmp_path):
    target = tmp_path / "busy.db"
    other = sqlite3.connect(target, isolation_level=None)
    other.execute("CREATE TABLE precious (x)")
    other.execute("INSERT INTO precious VALUES ('keep me')")
    other.execute("BEGIN EXCLUSIVE")                                # e.g. open in a DB browser
    started = time.monotonic()
    try:
        with pytest.raises(TimeoutError, match="locked by another program"):
            live.backup_to(target, timeout=0.5)
    finally:
        other.execute("ROLLBACK")
    assert time.monotonic() - started < 10                          # it used to wait for ever
    assert other.execute("SELECT x FROM precious").fetchone()[0] == "keep me"   # left alone
    other.close()
    live.backup_to(target)                                          # once it is free it works


def test_a_missing_folder_is_an_error_not_a_crash(live, tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        live.backup_to(tmp_path / "no" / "such" / "folder" / "b.db")
