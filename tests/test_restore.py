"""Restoring a backup: the counterpart of 'Back up database'."""
import sqlite3
from pathlib import Path

import pytest

from app.db import BackupError, Database
from app.db.core import SCHEMA_VERSION

from .conftest import numbers
from .test_agent import add_draw, win
from .test_upgrade import V1_SCHEMA


@pytest.fixture
def live(tmp_path):
    db = Database(tmp_path / "data" / "live.db")
    db.add_copy("A", numbers("100001-100003"), 750, "2025-01-01")
    yield db
    db.close()


def bond_numbers(db):
    return sorted(b["number"] for b in db.list_bonds())


def leftovers(db):
    """Files next to the data file other than the data file itself (and its lock)."""
    return sorted(p.name for p in Path(db.path).parent.iterdir()
                  if p.name != "live.db" and not p.name.endswith(".lock"))


# ------------------------------------------------------------------ the happy path
def test_restoring_replaces_everything_with_the_backup(live, tmp_path):
    live.log("Before the backup", "x")
    backup = tmp_path / "backup.db"
    live.backup_to(backup)
    live.add_loose_bonds(numbers("500001-500002"), 750, "2025-01-01")        # later changes ...
    live.add_copy("B", numbers("200001"), 750, "2025-01-01")
    add_draw(live, [win("100002")])
    assert len(live.list_bonds()) == 6 and live.list_draws()
    result = live.restore_from(backup)
    assert bond_numbers(live) == ["100001", "100002", "100003"]              # ... are gone
    assert [c["name"] for c in live.list_copies()] == ["A"]
    assert live.list_draws() == []
    assert (result["bonds"], result["copies"], result["draws"], result["version"]) == (
        3, 1, 0, SCHEMA_VERSION)
    actions = [r["action"] for r in live.list_activity()]
    assert actions[0] == "Backup restored" and "Before the backup" in actions
    assert live.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_the_data_as_it_was_is_kept_so_a_restore_can_be_undone(live, tmp_path):
    backup = tmp_path / "backup.db"
    live.backup_to(backup)
    live.add_loose_bonds(numbers("500001-500002"), 750, "2025-01-01")
    result = live.restore_from(backup)
    assert len(live.list_bonds()) == 3
    kept = result["safety_copy"]
    assert kept and ".before-restore-" in kept and kept.endswith(".bak")
    live.restore_from(kept)                                                  # go back
    assert bond_numbers(live) == ["100001", "100002", "100003", "500001", "500002"]


def test_the_program_keeps_working_normally_after_a_restore(live, tmp_path):
    backup = tmp_path / "backup.db"
    live.backup_to(backup)
    live.add_loose_bonds(numbers("500001"), 750, "2025-01-01")
    live.restore_from(backup)
    live.add_loose_bonds(numbers("600001"), 750, "2025-01-01")               # same connection
    draw = add_draw(live, [win("100002"), win("600001")])
    assert live.scan_for_matches(draw).new_pending == 2
    with live.tx():                                                          # transactions work
        live.log("After restore", "ok")
    assert live.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_an_older_backup_is_upgraded_once_restored(live, tmp_path):
    old = tmp_path / "from_the_old_version.db"
    con = sqlite3.connect(old)
    con.executescript(V1_SCHEMA)
    con.executescript("""
        INSERT INTO copies VALUES (1, 'Old copy', '300001', 2, NULL, '2026-01-01 10:00:00');
        INSERT INTO bonds VALUES (1, '300001', 300001, 750, '2025-01-10', 'active', 1, 1, '2026-01-01');
        INSERT INTO bonds VALUES (2, '300002', 300002, 750, '2025-01-10', 'won',    1, 2, '2026-01-01');
    """)
    con.commit()
    con.close()
    assert Database.inspect_backup(old)["version"] == 1
    live.restore_from(old)
    assert live.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert bond_numbers(live) == ["300001", "300002"]
    assert {b["status"] for b in live.list_bonds()} == {"active"}            # upgrade ran: back in play
    assert live.list_bonds()[0]["last_prize_date"] is None                   # v4 columns exist
    assert any(r["action"] == "Data file upgraded" for r in live.list_activity())


def test_an_in_memory_database_can_be_restored_too(tmp_path):
    source = Database(":memory:")
    source.add_copy("A", numbers("100001-100002"), 750, "2025-01-01")
    target = Database(":memory:")
    target.add_loose_bonds(numbers("999999"), 750, "2025-01-01")             # replaced by the restore
    backup = tmp_path / "b.db"
    source.backup_to(backup)
    result = target.restore_from(backup)
    assert result["safety_copy"] is None                                     # nothing on disk to keep
    assert bond_numbers(target) == ["100001", "100002"]


# ------------------------------------------------------------------ looking before leaping
def test_inspect_reports_what_the_file_holds_without_changing_it(live, tmp_path):
    add_draw(live, [win("100002")])
    live.scan_for_matches()
    live.approve_pending([live.list_pending()[0]["pending_id"]])
    backup = tmp_path / "b.db"
    live.backup_to(backup)
    before = backup.read_bytes()
    found = Database.inspect_backup(backup)
    assert (found["bonds"], found["copies"], found["draws"], found["wins"], found["sales"]) == (
        3, 1, 1, 1, 0)
    assert found["version"] == SCHEMA_VERSION and len(found["saved"]) == 16
    assert backup.read_bytes() == before                                     # opened read-only


def _make_text(tmp_path):
    path = tmp_path / "notes.db"
    path.write_text("this is not a database")
    return path


def _make_empty(tmp_path):
    path = tmp_path / "empty.db"
    path.write_bytes(b"")
    return path


def _make_other_database(tmp_path):
    path = tmp_path / "other.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE contacts (name TEXT)")
    con.commit()
    con.close()
    return path


def _make_newer(tmp_path):
    path = tmp_path / "newer.db"
    db = Database(path)
    db.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    db.close()
    return path


def _make_folder(tmp_path):
    path = tmp_path / "a_folder"
    path.mkdir()
    return path


@pytest.mark.parametrize("make, message", [
    (lambda tmp: tmp / "missing.db", "does not exist"),
    (_make_folder, "folder, not a backup file"),
    (_make_text, "not a database at all"),
    (_make_empty, "not a Prize Bond Manager data file"),
    (_make_other_database, "not a Prize Bond Manager data file"),
    (_make_newer, "newer version of the program"),
])
def test_files_that_are_not_backups_are_refused_and_nothing_changes(live, tmp_path, make, message):
    candidate = make(tmp_path)
    before = bond_numbers(live)
    with pytest.raises(BackupError, match=message):
        live.restore_from(candidate)
    assert bond_numbers(live) == before
    assert leftovers(live) == []                                             # not even a safety copy


def test_a_damaged_backup_is_refused_and_nothing_changes(live, tmp_path):
    big = Database(tmp_path / "big.db")
    big.add_loose_bonds(numbers("1000000-1003999"), 750, "2025-01-01")       # many pages
    big.close()
    damaged = tmp_path / "damaged.db"
    data = bytearray((tmp_path / "big.db").read_bytes())
    for offset in range(6 * 4096, 9 * 4096, 97):                             # scribble over the middle
        data[offset:offset + 40] = b"\xff" * 40
    damaged.write_bytes(bytes(data))
    with pytest.raises(BackupError, match="damaged"):
        live.restore_from(damaged)
    assert bond_numbers(live) == ["100001", "100002", "100003"]
    assert leftovers(live) == []


def test_the_data_file_cannot_restore_itself(live):
    with pytest.raises(BackupError, match="data file the program is using"):
        live.restore_from(live.path)
    assert len(live.list_bonds()) == 3


def test_a_locked_data_file_gives_up_with_a_message_and_leaves_nothing_behind(live, tmp_path):
    backup = tmp_path / "backup.db"
    live.backup_to(backup)
    live.add_loose_bonds(numbers("500001"), 750, "2025-01-01")
    live.conn.execute("PRAGMA busy_timeout = 100")
    other = sqlite3.connect(live.path, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")                                         # e.g. a DB viewer
    try:
        with pytest.raises(TimeoutError, match="locked by another program"):
            live.restore_from(backup, timeout=0.5)
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert "500001" in bond_numbers(live)                                    # nothing was replaced
    assert leftovers(live) == []                                             # no empty/redundant copy
    live.restore_from(backup)                                                # and it works when free
    assert "500001" not in bond_numbers(live)
