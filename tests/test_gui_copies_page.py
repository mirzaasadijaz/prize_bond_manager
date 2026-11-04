"""Headless tests: the Copies page - deleting copies (with or without their bonds), the button
states, and the Edit copy dialog."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QMessageBox  # noqa: E402

from app.db import Database  # noqa: E402
from app.ui import security  # noqa: E402
from app.ui.context import AppContext  # noqa: E402
from app.ui.dialogs.copy_dialogs import EditCopyDialog  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402

from .conftest import numbers  # noqa: E402
from .test_gui_smoke import box, qapp  # noqa: E402,F401  (fixtures)

OLD = "2025-01-01"


@pytest.fixture
def cctx(qapp):
    db = Database(":memory:")
    db.add_copy("A", numbers("100001-100003"), 750, OLD)
    db.add_copy("B", numbers("200001-200002"), 750, OLD)
    yield AppContext(db)
    db.close()


def copies_window(ctx):
    window = MainWindow(ctx)
    window.show_page("copies")
    return window, window.pages["copies"]


def select_copy(page, *names):
    rows = page.panel.visible_rows()
    page.panel.view.clearSelection()
    for index, row in enumerate(rows):
        if row["name"] in names:
            page.panel.view.selectionModel().select(
                page.panel.view.model().index(index, 0),
                page.panel.view.selectionModel().SelectionFlag.Select
                | page.panel.view.selectionModel().SelectionFlag.Rows)


def type_pin(monkeypatch, *answers):
    queue = list(answers)

    def fake(*args, **kwargs):
        value = queue.pop(0)
        return ("", False) if value is None else (value, True)
    monkeypatch.setattr(security.QInputDialog, "getText", staticmethod(fake))


def names(db):
    return sorted(c["name"] for c in db.list_copies())


# ------------------------------------------------------------------ deleting
def test_deleting_a_copy_can_keep_its_bonds_as_loose_bonds(cctx, qapp, box):
    window, page = copies_window(cctx)
    select_copy(page, "A")
    box.choice = "Delete copies, keep bonds"
    page._delete()
    assert names(cctx.db) == ["B"]
    loose = [b for b in cctx.db.list_bonds() if b["number"].startswith("1")]
    assert [b["number"] for b in loose] == ["100001", "100002", "100003"]
    assert all(b["copy_name"] is None and b["position"] is None for b in loose)
    assert len(cctx.db.list_bonds()) == 5                              # nothing else touched


def test_deleting_a_copy_can_delete_its_bonds_too(cctx, qapp, box):
    window, page = copies_window(cctx)
    select_copy(page, "A")
    box.choice = "Delete copies and bonds"
    page._delete()
    assert names(cctx.db) == ["B"]
    assert sorted(b["number"] for b in cctx.db.list_bonds()) == ["200001", "200002"]


def test_deleting_several_copies_at_once(cctx, qapp, box):
    window, page = copies_window(cctx)
    select_copy(page, "A", "B")
    box.choice = "Delete copies and bonds"
    page._delete()
    assert cctx.db.list_copies() == [] and cctx.db.list_bonds() == []
    question = next(text for text, _ in box.asked if text.startswith("Delete 2 copy/copies"))
    assert "A" in question and "B" in question                        # it names what it deletes


def test_what_you_sold_stays_on_the_sales_page_when_its_copy_is_deleted(cctx, qapp, box):
    db = cctx.db
    sold = next(b for b in db.list_bonds() if b["number"] == "100002")
    db.record_sale([sold["id"]], "2026-02-01", "Zed")
    window, page = copies_window(cctx)
    select_copy(page, "A")
    box.choice = "Delete copies and bonds"
    page._delete()
    (sale,) = db.list_sales()
    assert (sale["buyer"], sale["bonds"]) == ("Zed", 1)
    assert [b for b in db.list_bonds() if b["number"].startswith("1")] == []     # the bonds are gone


def test_cancelling_the_question_deletes_nothing(cctx, qapp, box):
    window, page = copies_window(cctx)
    select_copy(page, "A", "B")
    box.choice = "Cancel"
    page._delete()
    assert names(cctx.db) == ["A", "B"] and len(cctx.db.list_bonds()) == 5


def test_deleting_copies_needs_the_pin(cctx, qapp, monkeypatch, box):
    cctx.db.set_pin("1234")
    window, page = copies_window(cctx)
    select_copy(page, "A")
    box.choice = "Delete copies and bonds"
    type_pin(monkeypatch, "wrong")
    page._delete()
    assert names(cctx.db) == ["A", "B"]                                # wrong PIN: untouched
    type_pin(monkeypatch, "1234")
    page._delete()
    assert names(cctx.db) == ["B"]


# ------------------------------------------------------------------ buttons
def test_the_buttons_follow_the_selection(cctx, qapp):
    window, page = copies_window(cctx)
    page.panel.view.clearSelection()
    page._update_buttons()
    for widget in (page.view_button, page.rename_button, page.sell_button, page.delete_button,
                   page.bulk_edit_button, page.highlight_button):
        assert not widget.isEnabled()
    select_copy(page, "A")
    for widget in (page.view_button, page.rename_button, page.sell_button, page.delete_button,
                   page.bulk_edit_button, page.highlight_button):
        assert widget.isEnabled()
    select_copy(page, "A", "B")
    assert not page.view_button.isEnabled() and not page.rename_button.isEnabled()   # one copy only
    assert page.delete_button.isEnabled() and page.bulk_edit_button.isEnabled()


def test_bulk_edit_without_a_selection_says_what_to_do(cctx, qapp):
    window, page = copies_window(cctx)
    page.panel.view.clearSelection()
    page._bulk_edit()
    assert QMessageBox.shown[-1][:2] == ("information", "Bulk Edit")
    assert "Select at least one copy" in QMessageBox.shown[-1][2]


# ------------------------------------------------------------------ Edit copy
def test_the_edit_copy_dialog_renames_and_can_move_the_bonds_too(cctx, qapp):
    db = cctx.db
    copy_id = next(c["id"] for c in db.list_copies() if c["name"] == "A")
    dialog = EditCopyDialog(cctx, copy_id)
    assert dialog.name.text() == "A"
    dialog.name.setText("Book 1")
    dialog.note.setText("bought in Lahore")
    dialog.location.setText("Home safe")
    dialog.apply.setChecked(True)
    dialog._save()
    copy = db.get_copy(copy_id)
    assert (copy["name"], copy["note"], copy["location"]) == ("Book 1", "bought in Lahore", "Home safe")
    assert {b["location"] for b in db.list_bonds() if b["copy_id"] == copy_id} == {"Home safe"}
    assert {b["location"] for b in db.list_bonds() if b["number"].startswith("2")} == {None}


def test_a_copy_name_that_is_taken_is_explained(cctx, qapp):
    copy_id = next(c["id"] for c in cctx.db.list_copies() if c["name"] == "A")
    dialog = EditCopyDialog(cctx, copy_id)
    dialog.name.setText("b")                                           # names ignore capital letters
    dialog._save()
    assert dialog.result() != 1
    assert QMessageBox.shown[-1][:2] == ("warning", "Cannot save")
    assert cctx.db.get_copy(copy_id)["name"] == "A"
