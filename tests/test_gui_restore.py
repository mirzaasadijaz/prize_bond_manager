"""Headless tests: File -> Restore from backup... (and its confirmation, refusals and PIN)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sqlite3  # noqa: E402

import pytest  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QMessageBox  # noqa: E402

from app.db import Database  # noqa: E402
from app.ui import actions, security  # noqa: E402
from app.ui.context import AppContext  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402

from .conftest import numbers  # noqa: E402
from .test_gui_smoke import box, qapp  # noqa: E402,F401  (fixtures)
from .test_upgrade import V1_SCHEMA  # noqa: E402


@pytest.fixture
def world(qapp, tmp_path):
    """A file-backed data file with 3 bonds, a backup of it, and 2 bonds added afterwards."""
    db = Database(tmp_path / "live.db")
    db.add_copy("A", numbers("100001-100003"), 750, "2025-01-01")
    backup = tmp_path / "backup.db"
    db.backup_to(backup)
    db.add_loose_bonds(numbers("500001-500002"), 750, "2025-01-01")
    ctx = AppContext(db)
    window = MainWindow(ctx)
    yield ctx, window, backup, tmp_path
    db.close()


def choose_file(monkeypatch, path):
    monkeypatch.setattr(actions, "pick_open_file", lambda *a, **k: None if path is None else str(path))


def numbers_held(db):
    return sorted(b["number"] for b in db.list_bonds())


def type_pin(monkeypatch, *answers):
    queue = list(answers)

    def fake(*args, **kwargs):
        value = queue.pop(0)
        return ("", False) if value is None else (value, True)
    monkeypatch.setattr(security.QInputDialog, "getText", staticmethod(fake))


def test_the_file_menu_offers_restore_right_after_backup(world):
    ctx, window, backup, tmp = world
    file_menu = next(a.menu() for a in window.menuBar().actions() if a.text() == "&File")
    names = [a.text() for a in file_menu.actions() if a.text()]
    assert names.index("Restore from backup...") == names.index("Back up database...") + 1


def test_restoring_replaces_the_data_and_every_page_shows_it(world, monkeypatch, box):
    ctx, window, backup, tmp = world
    window.show_page("bonds")
    page = window.pages["bonds"]
    assert len(page.panels[None].all_rows()) == 5
    said = []
    ctx.status.connect(said.append)
    choose_file(monkeypatch, backup)
    box.choice = "Restore"
    actions.restore_backup(ctx, window)
    assert numbers_held(ctx.db) == ["100001", "100002", "100003"]
    assert len(page.panels[None].all_rows()) == 3                    # the page refreshed itself
    assert said[-1].startswith("Backup restored: 3 bond(s)")
    question = next(text for text, buttons in box.asked if "Restoring REPLACES" in text)
    assert "holds 3 bond(s) in 1 copy(ies)" in question               # what the backup holds ...
    assert "holds 5 bond(s) in 1 copy(ies)" in question               # ... and what is held now
    kind, title, text = QMessageBox.shown[-1]
    assert (kind, title) == ("information", "Backup restored")
    kept = list(tmp.glob("live.db.before-restore-*.bak"))
    assert len(kept) == 1 and str(kept[0]) in text                    # the way back is named


def test_the_way_back_works(world, monkeypatch, box):
    ctx, window, backup, tmp = world
    choose_file(monkeypatch, backup)
    box.choice = "Restore"
    actions.restore_backup(ctx, window)
    (kept,) = tmp.glob("live.db.before-restore-*.bak")
    choose_file(monkeypatch, kept)
    actions.restore_backup(ctx, window)
    assert numbers_held(ctx.db) == ["100001", "100002", "100003", "500001", "500002"]


def test_cancelling_the_file_dialog_does_nothing(world, monkeypatch, box):
    ctx, window, backup, tmp = world
    choose_file(monkeypatch, None)
    before = len(box.asked)
    actions.restore_backup(ctx, window)
    assert len(numbers_held(ctx.db)) == 5 and len(box.asked) == before


def test_saying_no_at_the_confirmation_changes_nothing(world, monkeypatch, box):
    ctx, window, backup, tmp = world
    choose_file(monkeypatch, backup)
    box.choice = "Cancel"
    actions.restore_backup(ctx, window)
    assert len(numbers_held(ctx.db)) == 5
    assert list(tmp.glob("*.bak")) == []                              # not even a safety copy
    assert any("Restoring REPLACES" in text for text, _ in box.asked)  # it did ask


def _text_file(tmp):
    path = tmp / "notes.db"
    path.write_text("hello")
    return path


@pytest.mark.parametrize("make, message", [
    (lambda tmp: tmp / "missing.db", "does not exist"),
    (_text_file, "not a database at all"),
])
def test_a_file_that_cannot_be_restored_is_explained_before_anything_is_asked(
        world, monkeypatch, box, make, message):
    ctx, window, backup, tmp = world
    choose_file(monkeypatch, make(tmp))
    actions.restore_backup(ctx, window)
    kind, title, text = QMessageBox.shown[-1]
    assert (kind, title) == ("warning", "Cannot restore this file") and message in text
    assert not any("Restoring REPLACES" in t for t, _ in box.asked)
    assert len(numbers_held(ctx.db)) == 5


def test_the_data_file_itself_is_refused_before_anything_is_asked(world, monkeypatch, box):
    ctx, window, backup, tmp = world
    choose_file(monkeypatch, ctx.db.path)
    box.choice = "Restore"
    actions.restore_backup(ctx, window)
    kind, title, text = QMessageBox.shown[-1]
    assert (kind, title) == ("warning", "Cannot restore this file")
    assert "data file the program is using" in text
    assert not any("Restoring REPLACES" in t for t, _ in box.asked)
    assert len(numbers_held(ctx.db)) == 5


def test_a_failure_while_restoring_says_so_and_changes_nothing(world, monkeypatch, box):
    ctx, window, backup, tmp = world

    def locked(*args, **kwargs):
        raise TimeoutError("A file needed for this is locked by another program.")
    monkeypatch.setattr(ctx.db, "restore_from", locked)
    choose_file(monkeypatch, backup)
    box.choice = "Restore"
    actions.restore_backup(ctx, window)
    kind, title, text = QMessageBox.shown[-1]
    assert (kind, title) == ("warning", "Restore failed")
    assert "locked by another program" in text and "Your data was not changed" in text
    assert len(numbers_held(ctx.db)) == 5


def test_an_older_backup_says_it_will_be_upgraded(world, monkeypatch, box):
    ctx, window, backup, tmp = world
    old = tmp / "old.db"
    con = sqlite3.connect(old)
    con.executescript(V1_SCHEMA)
    con.executescript("INSERT INTO copies VALUES (1, 'Old', '300001', 1, NULL, '2026-01-01 10:00:00');"
                      "INSERT INTO bonds VALUES (1, '300001', 300001, 750, '2025-01-10', 'active', 1, 1, '2026-01-01');")
    con.commit()
    con.close()
    choose_file(monkeypatch, old)
    box.choice = "Restore"
    actions.restore_backup(ctx, window)
    assert any("older version of the program; it is upgraded" in text for text, _ in box.asked)
    assert numbers_held(ctx.db) == ["300001"]


def test_restoring_needs_the_pin(world, monkeypatch, box):
    ctx, window, backup, tmp = world
    ctx.db.set_pin("1234")
    opened = []
    monkeypatch.setattr(actions, "pick_open_file", lambda *a, **k: opened.append(1))
    type_pin(monkeypatch, "wrong")
    actions.restore_backup(ctx, window)
    assert opened == []                                               # wrong PIN: no file dialog
    assert len(numbers_held(ctx.db)) == 5
