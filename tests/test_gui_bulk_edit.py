"""Headless tests: the two bulk-edit dialogs, and that every edit which can create a new match
(bulk edits, Edit sale) lets the win-checking agent look again."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QDialog, QLabel, QMessageBox  # noqa: E402

from app.db import Database  # noqa: E402
from app.ui.context import AppContext  # noqa: E402
from app.ui.dialogs.bulk_edit_bonds import BulkEditBondsDialog  # noqa: E402
from app.ui.dialogs.bulk_edit_copies import BulkEditCopiesDialog  # noqa: E402
from app.ui.dialogs.sale_details import EditSaleDialog, SaleDetailsDialog  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402

from .conftest import numbers  # noqa: E402
from .test_agent import add_draw, win  # noqa: E402
from .test_gui_smoke import box, qapp  # noqa: E402,F401  (fixtures)

OLD = "2025-01-01"


@pytest.fixture
def uctx(qapp):
    db = Database(":memory:")
    db.add_copy("A", numbers("100001-100005"), 750, OLD)
    db.add_copy("B", numbers("200001-200003"), 750, OLD)
    db.add_loose_bonds(numbers("300001-300003"), 750, OLD)
    yield AppContext(db)
    db.close()


def bond(db, number):
    (row,) = [b for b in db.list_bonds() if b["number"] == number]
    return row


def copy_id(db, name):
    return next(c["id"] for c in db.list_copies() if c["name"] == name)


def accept_after(monkeypatch, dialog_class, act):
    """Replace ``exec`` so the dialog fills itself in, saves, and reports 'Accepted'."""
    def fake_exec(self):
        act(self)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(dialog_class, "exec", fake_exec)


# ------------------------------------------------------------------ the bonds dialog
def test_bulk_bonds_dialog_leaves_unticked_fields_alone(uctx):
    db = uctx.db
    dlg = BulkEditBondsDialog(uctx, [bond(db, "100001")["id"], bond(db, "100002")["id"]])
    assert not any(w.isEnabled() for w in (dlg.copy_combo, dlg.purchase_date, dlg.location,
                                           dlg.last_prize_date))          # off until ticked
    dlg.location_check.setChecked(True)
    dlg.location.setText("  Bank locker ")
    dlg._save()
    assert dlg.result() == QDialog.DialogCode.Accepted and dlg.updated_count == 2
    row = bond(db, "100001")
    assert (row["location"], row["purchase_date"], row["copy_name"], row["position"]) == (
        "Bank locker", OLD, "A", 1)


def test_bulk_bonds_dialog_moves_bonds_into_the_chosen_copy(uctx):
    db = uctx.db
    dlg = BulkEditBondsDialog(uctx, [bond(db, "300001")["id"], bond(db, "300002")["id"]])
    dlg.copy_check.setChecked(True)
    dlg.copy_combo.setCurrentIndex(dlg.copy_combo.findData(copy_id(db, "B")))
    dlg._save()
    assert dlg.updated_count == 2
    assert [(bond(db, n)["copy_name"], bond(db, n)["position"]) for n in ("300001", "300002")] == [
        ("B", 4), ("B", 5)]


def test_bulk_bonds_dialog_clears_a_date_with_the_unknown_tick(uctx):
    db = uctx.db
    ids = [bond(db, "100001")["id"], bond(db, "100002")["id"]]
    dlg = BulkEditBondsDialog(uctx, ids)
    dlg.purchase_check.setChecked(True)
    dlg.purchase_date.set_value(None)                       # the 'Unknown' tick
    dlg._save()
    assert bond(db, "100001")["purchase_date"] is None and bond(db, "100002")["purchase_date"] is None


def test_bulk_bonds_dialog_explains_problems_and_stays_open(uctx):
    db = uctx.db
    db.add_loose_bonds(numbers("100001"), 750, OLD)         # twin of A's first bond
    twin = next(b for b in db.list_bonds() if b["number"] == "100001" and b["copy_id"] is None)
    dlg = BulkEditBondsDialog(uctx, [twin["id"], bond(db, "300001")["id"]])
    dlg.copy_check.setChecked(True)
    dlg.copy_combo.setCurrentIndex(dlg.copy_combo.findData(copy_id(db, "A")))
    dlg._save()
    assert dlg.result() != QDialog.DialogCode.Accepted
    kind, title, text = QMessageBox.shown[-1]
    assert (kind, title) == ("warning", "Cannot update bonds") and "already holds" in text
    assert bond(db, "300001")["copy_id"] is None            # nothing was moved


def test_bulk_bonds_dialog_refuses_sold_bonds(uctx):
    db = uctx.db
    db.record_sale([bond(db, "100002")["id"]], "2026-02-01", "Zed")
    dlg = BulkEditBondsDialog(uctx, [bond(db, "100001")["id"], bond(db, "100002")["id"]])
    dlg.location_check.setChecked(True)
    dlg.location.setText("Safe")
    dlg._save()
    assert dlg.result() != QDialog.DialogCode.Accepted
    assert "was sold" in QMessageBox.shown[-1][2]


# ------------------------------------------------------------------ the copies dialog
def test_bulk_copies_dialog_sets_the_price_and_reports_it(uctx):
    db = uctx.db
    copies = [c for c in db.list_copies() if c["name"] in ("A", "B")]
    dlg = BulkEditCopiesDialog(uctx, copies)
    assert any("8 held bond(s) in 2 selected copies" in w.text() for w in dlg.findChildren(QLabel))
    dlg.price.set_value(1500)
    dlg._save()
    assert dlg.result() == QDialog.DialogCode.Accepted
    assert dlg.result_info == {"copies": 2, "updated": 8, "sold_skipped": 0, "pending_removed": 0}
    assert {b["denomination"] for b in db.list_bonds() if b["copy_name"] in ("A", "B")} == {1500}


def test_bulk_copies_dialog_needs_a_valid_price(uctx):
    dlg = BulkEditCopiesDialog(uctx, [uctx.db.list_copies()[0]])
    dlg.price.setEditText("abc")                           # the user types something that is no price
    assert dlg.price.value() is None
    dlg._save()
    assert dlg.result() != QDialog.DialogCode.Accepted
    assert QMessageBox.shown[-1][:2] == ("warning", "Cannot update copies")


# ------------------------------------------------------------------ the agent looks again
def test_a_bulk_edit_on_the_bonds_page_lets_the_agent_look_again(uctx, qapp, monkeypatch, box):
    db = uctx.db
    add_draw(db, [win("300002")], date="2026-10-01")
    db.bulk_update_bonds([bond(db, "300002")["id"]], purchase_date="2026-11-01")   # bought later
    uctx.run_agent("bonds", force=True)
    assert db.pending_count() == 0
    window = MainWindow(uctx)
    window.show_page("bonds")
    page = window.pages["bonds"]
    page.panels[None].view.selectAll()

    def clear_the_purchase_date(dialog):
        dialog.purchase_check.setChecked(True)
        dialog.purchase_date.set_value(None)
        dialog._save()
    accept_after(monkeypatch, BulkEditBondsDialog, clear_the_purchase_date)
    page._bulk_edit()
    assert db.pending_count() == 1                         # found without anybody pressing Run agent
    assert any("win-checking agent found 1 bond" in text for text, _ in box.asked)


def test_a_bulk_price_change_on_the_copies_page_lets_the_agent_look_again(uctx, qapp,
                                                                          monkeypatch, box):
    db = uctx.db
    add_draw(db, [win("100002")], denomination=1500)
    uctx.run_agent("bonds", force=True)
    assert db.pending_count() == 0                         # the copies are Rs 750
    window = MainWindow(uctx)
    window.show_page("copies")
    page = window.pages["copies"]
    page.panel.view.selectAll()

    def make_it_1500(dialog):
        dialog.price.set_value(1500)
        dialog._save()
    accept_after(monkeypatch, BulkEditCopiesDialog, make_it_1500)
    page._bulk_edit()
    assert [p["bond_number"] for p in db.list_pending()] == ["100002"]
    assert QMessageBox.shown[-1][1] == "Bulk Edit"         # the usual summary came first


def test_editing_a_sale_date_on_the_sales_page_lets_the_agent_look_again(uctx, qapp,
                                                                         monkeypatch, box):
    db = uctx.db
    add_draw(db, [win("100001")], date="2026-10-01")
    db.record_sale([bond(db, "100001")["id"]], "2026-09-01", "Zed")   # sold before the draw
    uctx.run_agent("bonds", force=True)
    assert db.pending_count() == 0                         # so it was not yours on draw day
    window = MainWindow(uctx)
    window.show_page("sales")
    page = window.pages["sales"]
    page.panel.view.selectRow(0)

    def sold_later(dialog):
        dialog.date.set_value("2026-11-01")                # now it was yours on draw day
        dialog._save()
    accept_after(monkeypatch, EditSaleDialog, sold_later)
    page._edit()
    assert [p["bond_number"] for p in db.list_pending()] == ["100001"]


def test_editing_a_sale_date_inside_the_sale_details_lets_the_agent_look_again(uctx, qapp,
                                                                               monkeypatch, box):
    db = uctx.db
    add_draw(db, [win("100001")], date="2026-10-01")
    sale_id = db.record_sale([bond(db, "100001")["id"]], "2026-09-01", "Zed")
    uctx.run_agent("bonds", force=True)
    assert db.pending_count() == 0
    dialog = SaleDetailsDialog(uctx, sale_id)

    def sold_later(edit):
        edit.date.set_value("2026-11-01")
        edit._save()
    accept_after(monkeypatch, EditSaleDialog, sold_later)
    dialog._edit()
    assert dialog.changed is True
    assert [p["bond_number"] for p in db.list_pending()] == ["100001"]


def test_editing_a_sale_date_earlier_still_takes_the_match_off_the_list(uctx, qapp,
                                                                        monkeypatch, box):
    db = uctx.db
    add_draw(db, [win("100001")], date="2026-10-01")
    sale_id = db.record_sale([bond(db, "100001")["id"]], "2026-11-01", "Zed")
    uctx.run_agent("bonds", force=True)
    assert db.pending_count() == 1                         # yours on draw day
    dialog = SaleDetailsDialog(uctx, sale_id)

    def sold_earlier(edit):
        edit.date.set_value("2026-09-01")
        edit._save()
    accept_after(monkeypatch, EditSaleDialog, sold_earlier)
    dialog._edit()
    assert db.pending_count() == 0
