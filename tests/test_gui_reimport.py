"""The import dialog warns before the same file is imported a second time (headless Qt)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")

from app.ui.dialogs import import_dialog  # noqa: E402
from app.ui.dialogs.import_dialog import ImportDialog  # noqa: E402
from tests.test_gui_smoke import ctx, qapp  # noqa: E402,F401


@pytest.fixture
def books(tmp_path):
    path = tmp_path / "books.csv"
    path.write_text("Copy,Bond Number,Denomination\nBook A,610001,750\nBook A,610002,750\n"
                    "Book B,620001,750\n", encoding="utf-8")
    return path


def _open(ctx, qapp, path):
    dlg = ImportDialog(ctx, None, str(path))
    dlg.show()
    qapp.processEvents()
    return dlg


def test_first_import_has_no_reimport_warning(ctx, qapp, books, monkeypatch):
    asked = []
    monkeypatch.setattr(import_dialog, "confirm", lambda *a, **k: asked.append(a) or True)
    dlg = _open(ctx, qapp, books)
    assert dlg.held_note.isHidden()
    dlg._import()
    assert asked == [] and dlg.result.added == 3


def test_second_import_is_flagged_and_cancel_writes_nothing(ctx, qapp, books, monkeypatch):
    monkeypatch.setattr(import_dialog, "confirm", lambda *a, **k: True)
    _open(ctx, qapp, books)._import()
    before = ctx.db.counts()

    asked = []
    monkeypatch.setattr(import_dialog, "confirm", lambda *a, **k: asked.append(a) or False)
    dlg = _open(ctx, qapp, books)
    assert "imported before" in dlg.held_note.text() and "Book A" in dlg.held_note.text()
    dlg._import()
    assert len(asked) == 1 and "Book A, Book B" in asked[0][2]
    assert ctx.db.counts() == before and dlg.result is None


def test_second_import_goes_ahead_when_confirmed(ctx, qapp, books, monkeypatch):
    monkeypatch.setattr(import_dialog, "confirm", lambda *a, **k: True)
    _open(ctx, qapp, books)._import()
    dlg = _open(ctx, qapp, books)
    dlg._import()
    assert dlg.result.added == 3
    assert {"Book A (2)", "Book B (2)"} <= {c["name"] for c in ctx.db.list_copies()}


def test_skip_existing_needs_no_question(ctx, qapp, books, monkeypatch):
    monkeypatch.setattr(import_dialog, "confirm", lambda *a, **k: True)
    _open(ctx, qapp, books)._import()
    asked = []
    monkeypatch.setattr(import_dialog, "confirm", lambda *a, **k: asked.append(a) or True)
    dlg = _open(ctx, qapp, books)
    dlg.skip_existing.setChecked(True)
    assert "left out" in dlg.held_note.text()
    dlg._import()
    assert asked == [] and dlg.result.added == 0
