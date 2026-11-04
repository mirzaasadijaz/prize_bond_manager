"""Headless tests: the Edit draw dialog and its button on the Draw Results page."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QDialog, QMessageBox  # noqa: E402

from app.db import Database  # noqa: E402
from app.ui import security  # noqa: E402
from app.ui.context import AppContext  # noqa: E402
from app.ui.dialogs.edit_draw import EditDrawDialog, describe_change  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402

from .conftest import numbers  # noqa: E402
from .test_agent import add_draw, win  # noqa: E402
from .test_gui_smoke import box, qapp  # noqa: E402,F401  (fixtures)

OLD = "2025-01-01"


@pytest.fixture
def uctx(qapp):
    db = Database(":memory:")
    db.add_copy("A", numbers("100001-100005"), 750, OLD)
    db.add_copy("B", numbers("200001-200003"), 1500, OLD)
    yield AppContext(db)
    db.close()


def type_pin(monkeypatch, *answers):
    queue = list(answers)

    def fake(*args, **kwargs):
        value = queue.pop(0)
        return ("", False) if value is None else (value, True)
    monkeypatch.setattr(security.QInputDialog, "getText", staticmethod(fake))


def record_agent_runs(ctx, monkeypatch):
    runs = []
    real = ctx.run_agent
    monkeypatch.setattr(ctx, "run_agent", lambda *a, **k: runs.append(a) or real(*a, **k))
    return runs


def draws_page(ctx):
    window = MainWindow(ctx)
    window.show_page("draws")
    return window, window.pages["draws"]


def fill_in_and_accept(monkeypatch, act):
    """Make the page's dialog fill itself in and save instead of waiting for a person."""
    def fake_exec(self):
        act(self)
        return QDialog.DialogCode.Accepted if self.result_info["changed"] else 0
    monkeypatch.setattr(EditDrawDialog, "exec", fake_exec)


# ------------------------------------------------------------------ the dialog
def test_the_dialog_starts_with_the_draws_details(uctx):
    draw_id = add_draw(uctx.db, [win("100002")], date="2026-10-01", denomination=750,
                       label="Draw 98", location="Lahore")
    dlg = EditDrawDialog(uctx, draw_id)
    assert (dlg.date.value(), dlg.price.value(), dlg.price.is_any) == ("2026-10-01", 750, False)
    assert (dlg.name.text(), dlg.location.value()) == ("Draw 98", "Lahore")


def test_a_draw_for_every_price_starts_as_any_denomination(uctx):
    draw_id = add_draw(uctx.db, [win("100002")], denomination=None)
    dlg = EditDrawDialog(uctx, draw_id)
    assert dlg.price.is_any and dlg.price.value() is None


def test_saving_changes_the_draw_and_reports_what_it_did(uctx):
    db = uctx.db
    draw_id = add_draw(db, [win("100002")], date="2026-10-01", label="Draw 98", location="Lahore")
    dlg = EditDrawDialog(uctx, draw_id)
    dlg.date.set_value("2026-10-15")
    dlg.name.setText("Draw #98")
    dlg.location.setText("  ")
    dlg._save()
    assert dlg.result() == QDialog.DialogCode.Accepted
    assert dlg.result_info == {"changed": ["draw_date", "label", "location"],
                               "pending_removed": 0, "wins_updated": 0}
    draw = db.get_draw(draw_id)
    assert (draw["draw_date"], draw["label"], draw["location"], draw["denomination"]) == (
        "2026-10-15", "Draw #98", None, 750)


def test_any_denomination_can_be_chosen(uctx):
    draw_id = add_draw(uctx.db, [win("100002")])
    dlg = EditDrawDialog(uctx, draw_id)
    dlg.price.set_value(None)                                     # the 'Any denomination' entry
    dlg._save()
    assert dlg.result() == QDialog.DialogCode.Accepted
    assert uctx.db.get_draw(draw_id)["denomination"] is None


def test_something_typed_that_is_no_price_is_explained(uctx):
    draw_id = add_draw(uctx.db, [win("100002")])
    dlg = EditDrawDialog(uctx, draw_id)
    dlg.price.setEditText("abc")
    dlg._save()
    assert dlg.result() != QDialog.DialogCode.Accepted
    kind, title, text = QMessageBox.shown[-1]
    assert (kind, title) == ("warning", "Cannot save") and "whole number of rupees" in text
    assert uctx.db.get_draw(draw_id)["denomination"] == 750


def test_a_clash_with_another_draw_is_explained_and_nothing_changes(uctx):
    db = uctx.db
    add_draw(db, [win("100002")], date="2026-10-01")
    second = add_draw(db, [win("100003")], date="2026-10-15")
    dlg = EditDrawDialog(uctx, second)
    dlg.date.set_value("2026-10-01")
    dlg._save()
    assert dlg.result() != QDialog.DialogCode.Accepted
    assert "already a draw on 2026-10-01 for Rs 750" in QMessageBox.shown[-1][2]
    assert db.get_draw(second)["draw_date"] == "2026-10-15"


def test_a_price_that_would_contradict_approved_wins_is_explained(uctx):
    db = uctx.db
    draw_id = add_draw(db, [win("100002")])
    uctx.run_agent("x", force=True)
    uctx.agent.approve_all()
    dlg = EditDrawDialog(uctx, draw_id)
    dlg.price.set_value(1500)
    dlg._save()
    assert dlg.result() != QDialog.DialogCode.Accepted
    assert "Undo those approvals" in QMessageBox.shown[-1][2]
    assert db.get_draw(draw_id)["denomination"] == 750


def test_the_status_sentence_says_what_happened():
    assert describe_change({"changed": ["draw_date", "label"], "pending_removed": 2,
                            "wins_updated": 1}) == (
        "Draw updated (date, name). 2 waiting match(es) no longer applied and were removed. "
        "1 approved win(s) now show the correction.")
    assert describe_change({"changed": ["location"], "pending_removed": 0,
                            "wins_updated": 0}) == "Draw updated (location)."


# ------------------------------------------------------------------ the Draw Results page
def test_the_edit_button_needs_exactly_one_draw(uctx, qapp):
    add_draw(uctx.db, [win("100002")], date="2026-10-01")
    add_draw(uctx.db, [win("100003")], date="2026-10-15")
    window, page = draws_page(uctx)
    assert not page.edit_draw_button.isEnabled()                  # nothing selected
    page.draws.view.selectRow(0)
    assert page.edit_draw_button.isEnabled()
    page.draws.view.selectAll()
    assert not page.edit_draw_button.isEnabled()                  # two draws: ambiguous


def test_editing_a_draw_on_the_page_lets_the_agent_look_again(uctx, qapp, monkeypatch, box):
    db = uctx.db
    db.bulk_update_bonds([next(b["id"] for b in db.list_bonds() if b["number"] == "100002")],
                         purchase_date="2026-10-05")
    add_draw(db, [win("100002")], date="2026-10-01")
    uctx.run_agent("x", force=True)
    assert db.pending_count() == 0                                # bought after the draw
    window, page = draws_page(uctx)
    page.draws.view.selectRow(0)
    said = []
    uctx.status.connect(said.append)
    runs = record_agent_runs(uctx, monkeypatch)

    def move_it_later(dialog):
        dialog.date.set_value("2026-10-10")
        dialog._save()
    fill_in_and_accept(monkeypatch, move_it_later)
    page._edit_draw()
    assert [p["bond_number"] for p in db.list_pending()] == ["100002"]     # found by itself
    assert any("win-checking agent found 1 bond" in text for text, _ in box.asked)
    assert said[-1] == "Draw updated (date)."
    assert runs == [("draw", page.draws.selected_rows()[0]["id"])]    # only this draw is scanned


def test_a_name_change_does_not_bother_the_agent(uctx, qapp, monkeypatch, box):
    add_draw(uctx.db, [win("100002")], label="Draw 98")
    window, page = draws_page(uctx)
    page.draws.view.selectRow(0)
    asked_before = len(box.asked)
    runs = record_agent_runs(uctx, monkeypatch)

    def rename(dialog):
        dialog.name.setText("Draw #98")
        dialog._save()
    fill_in_and_accept(monkeypatch, rename)
    page._edit_draw()
    assert uctx.db.list_draws()[0]["label"] == "Draw #98"
    assert len(box.asked) == asked_before
    assert runs == []                          # a new name cannot create matches: no scan started


def test_editing_a_draw_needs_the_pin(uctx, qapp, monkeypatch, box):
    db = uctx.db
    draw_id = add_draw(db, [win("100002")], label="Draw 98")
    db.set_pin("1234")
    window, page = draws_page(uctx)
    page.draws.view.selectRow(0)
    opened = []
    monkeypatch.setattr(EditDrawDialog, "exec", lambda self: opened.append(1) or 0)
    type_pin(monkeypatch, "wrong")
    page._edit_draw()
    assert opened == []                                           # wrong PIN: the editor stays shut
    type_pin(monkeypatch, "1234")
    page._edit_draw()
    assert opened == [1]                                          # right PIN: it opens
    assert db.get_draw(draw_id)["label"] == "Draw 98"


def test_double_clicking_a_draw_opens_the_editor(uctx, qapp, monkeypatch):
    add_draw(uctx.db, [win("100002")])
    window, page = draws_page(uctx)
    page.draws.view.selectRow(0)
    opened = []
    monkeypatch.setattr(EditDrawDialog, "exec", lambda self: opened.append(1) or 0)
    page.draws.row_activated.emit(page.draws.selected_rows()[0])
    assert opened == [1]
