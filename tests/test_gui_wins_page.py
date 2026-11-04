"""Headless tests: the Win List page, above all 'Undo approval' as the user sees it."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QDialog  # noqa: E402

from app.db import Database  # noqa: E402
from app.ui import security  # noqa: E402
from app.ui.context import AppContext  # noqa: E402
from app.ui.dialogs.win_details import EditWinDetailsDialog  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.pages import wins_page  # noqa: E402

from .conftest import numbers  # noqa: E402
from .test_agent import add_draw, win  # noqa: E402
from .test_gui_smoke import box, qapp, reports_shown  # noqa: E402,F401  (fixtures)

OLD = "2025-01-01"


@pytest.fixture
def wctx(qapp):
    """Two approved wins (100002 and 100003) from one draw held in Lahore."""
    db = Database(":memory:")
    db.add_copy("A", numbers("100001-100005"), 750, OLD)
    add_draw(db, [win("100002", amount=1500000), win("100003", "2nd Prize", 500000)],
             location="Lahore")
    ctx = AppContext(db)
    ctx.run_agent("x", force=True)
    ctx.agent.approve_all()
    yield ctx
    db.close()


def wins_window(ctx):
    window = MainWindow(ctx)
    window.show_page("wins")
    return window, window.pages["wins"]


def type_pin(monkeypatch, *answers):
    queue = list(answers)

    def fake(*args, **kwargs):
        value = queue.pop(0)
        return ("", False) if value is None else (value, True)
    monkeypatch.setattr(security.QInputDialog, "getText", staticmethod(fake))


# ------------------------------------------------------------------ Undo approval
def test_undoing_an_approval_end_to_end(wctx, qapp, box, reports_shown):
    """The story of the original bug, through the real pages."""
    db = wctx.db
    window, page = wins_window(wctx)
    assert len(page.panel.all_rows()) == 2
    assert "(" not in window.nav["pending"].text()                     # nothing waiting
    page.panel.view.selectRow(0)
    chosen = page.panel.selected_rows()[0]["bond_number"]
    other = ({"100002", "100003"} - {chosen}).pop()

    box.choice = "Undo approval"
    page._revert()

    question = next(text for text, _ in box.asked if text.startswith("Remove 1 win(s)"))
    assert "'Rejected' view of Pending Wins (note: Win reverted)" in question
    assert [w["bond_number"] for w in db.list_wins()] == [other]       # the other win stays
    assert [r["bond_number"] for r in page.panel.all_rows()] == [other]    # the page refreshed
    assert "(" not in window.nav["pending"].text()                     # no "waiting" badge came back
    assert db.pending_count() == 0

    window.show_page("pending")
    pending = window.pages["pending"]
    pending.view.setCurrentIndex(pending.view.findData("rejected"))
    assert [(r["bond_number"], r["check"]) for r in pending.panel.all_rows()] == [
        (chosen, "Win reverted")]                                      # where the user can find it

    pending.panel.view.selectRow(0)
    pending._restore()                                                 # "review it again"
    assert pending.panel.all_rows() == []                              # (the Rejected view is empty)
    pending.view.setCurrentIndex(pending.view.findData("pending"))
    assert [r["bond_number"] for r in pending.panel.all_rows()] == [chosen]
    assert "(1)" in window.nav["pending"].text()

    pending.panel.view.selectRow(0)
    box.choice = "Approve"
    pending._approve(pending.panel.selected_rows())                    # and approve it again
    assert sorted(w["bond_number"] for w in db.list_wins()) == ["100002", "100003"]
    assert db.pending_count() == 0


def test_undo_approval_can_be_cancelled(wctx, qapp, box):
    window, page = wins_window(wctx)
    page.panel.view.selectAll()
    box.choice = "Cancel"
    page._revert()
    assert len(wctx.db.list_wins()) == 2 and wctx.db.list_pending("rejected") == []


def test_undo_approval_does_nothing_without_a_selection(wctx, qapp, box):
    window, page = wins_window(wctx)
    asked = len(box.asked)
    page._revert()
    assert len(wctx.db.list_wins()) == 2 and len(box.asked) == asked
    assert not page.revert_button.isEnabled() and not page.details_button.isEnabled()
    assert page.report_button.isEnabled() and page.save_button.isEnabled()


def test_undo_approval_needs_the_pin(wctx, qapp, monkeypatch, box):
    wctx.db.set_pin("1234")
    window, page = wins_window(wctx)
    page.panel.view.selectAll()
    box.choice = "Undo approval"
    type_pin(monkeypatch, "wrong")
    page._revert()
    assert len(wctx.db.list_wins()) == 2                               # wrong PIN: untouched
    type_pin(monkeypatch, "1234")
    page._revert()
    assert wctx.db.list_wins() == []                                   # right PIN: done
    assert len(wctx.db.list_pending("rejected")) == 2


def test_undo_approval_says_only_the_selected_bond_is_affected_for_a_shared_number(qapp, box):
    db = Database(":memory:")
    db.add_copy("A", numbers("100001-100005"), 750, OLD)
    db.add_copy("B", numbers("100001-100005"), 750, OLD)               # the same numbers again
    add_draw(db, [win("100002")])
    ctx = AppContext(db)
    ctx.run_agent("x", force=True)
    ctx.agent.approve_all()
    window, page = wins_window(ctx)
    assert len(page.panel.all_rows()) == 2
    page.panel.view.selectRow(0)
    box.choice = "Undo approval"
    page._revert()
    question = next(text for text, _ in box.asked if text.startswith("Remove 1 win(s)"))
    assert "Only the selected bond(s) are affected" in question
    assert len(db.list_wins()) == 1                                    # the twin keeps its win
    (rejected,) = db.list_pending("rejected")
    assert rejected["note"] == "Win reverted"
    db.close()


# ------------------------------------------------------------------ the other buttons
def test_status_location_and_feedback_are_set_for_the_selected_wins_only(wctx, qapp, monkeypatch):
    window, page = wins_window(wctx)
    page.panel.view.selectRow(0)
    chosen = page.panel.selected_rows()[0]["bond_number"]

    def fill_in(dialog):
        dialog.status.setCurrentIndex(dialog.status.findData("Claim submitted"))
        dialog.location.setText("Bank branch 7")
        dialog.location.textEdited.emit("Bank branch 7")               # as if typed
        dialog.feedback.setPlainText("Handed in on Monday")
        dialog._save()
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(EditWinDetailsDialog, "exec", fill_in)
    page._details()
    wins = {w["bond_number"]: w for w in wctx.db.list_wins()}
    assert (wins[chosen]["claim_status"], wins[chosen]["location"], wins[chosen]["feedback"]) == (
        "Claim submitted", "Bank branch 7", "Handed in on Monday")
    other = wins[({"100002", "100003"} - {chosen}).pop()]
    assert (other["claim_status"], other["location"], other["feedback"]) == (
        "Not claimed yet", "Lahore", None)                             # the other win is untouched


def test_win_details_need_the_pin(wctx, qapp, monkeypatch):
    wctx.db.set_pin("1234")
    window, page = wins_window(wctx)
    page.panel.view.selectRow(0)
    opened = []
    monkeypatch.setattr(EditWinDetailsDialog, "exec", lambda self: opened.append(1) or 0)
    type_pin(monkeypatch, "wrong")
    page._details()
    assert opened == []
    type_pin(monkeypatch, "1234")
    page._details()
    assert opened == [1]


def test_show_report_covers_the_selection_or_everything_shown(wctx, qapp, reports_shown):
    window, page = wins_window(wctx)
    page._show()                                                       # nothing selected
    assert sorted(w["bond_number"] for w in reports_shown[-1][1]) == ["100002", "100003"]
    page.panel.view.selectRow(0)
    chosen = page.panel.selected_rows()[0]["bond_number"]
    page._show()
    assert [w["bond_number"] for w in reports_shown[-1][1]] == [chosen]
    assert reports_shown[-1][0] == "Win report"


def test_save_report_button_saves_the_same_wins(wctx, qapp, monkeypatch):
    window, page = wins_window(wctx)
    saved = []
    monkeypatch.setattr(wins_page, "save_report", lambda parent, wins: saved.append(wins))
    page._save()
    assert sorted(w["bond_number"] for w in saved[-1]) == ["100002", "100003"]
    page.panel.view.selectRow(0)
    page._save()
    assert len(saved[-1]) == 1


def test_double_clicking_a_win_opens_its_report(wctx, qapp, reports_shown):
    window, page = wins_window(wctx)
    page.panel.view.selectRow(0)
    page.panel.row_activated.emit(page.panel.selected_rows()[0])
    assert len(reports_shown) == 1 and len(reports_shown[0][1]) == 1
