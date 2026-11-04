"""Copies (books / batches): every copy with its first number, size and what is left."""
from __future__ import annotations

from PyQt6.QtWidgets import QDialog, QMessageBox

from .. import actions
from ..context import AppContext
from ..dialogs.bulk_edit_copies import BulkEditCopiesDialog
from ..dialogs.copy_dialogs import CopyContentsDialog, EditCopyDialog
from ..highlight import copy_row_style, highlight_button
from ..table_model import Col
from ..widgets import PageHeader, TablePanel, button, dash, thousands
from .base import BasePage


def _price(copy: dict) -> str:
    low, high = copy["min_denomination"], copy["max_denomination"]
    if low is None:
        return ""
    return f"{low:,}" if low == high else f"{low:,} - {high:,}"


class CopiesPage(BasePage):
    COLUMNS = [
        Col("name", "Copy (book)", 170),
        Col("first_number", "1st bond number", 130, fmt=dash),
        Col("size", "Positions", 90, "right", numeric=True, export_raw=True,
            fmt=lambda v, r: thousands(v)),
        Col("bonds", "Held", 70, "right", numeric=True, export_raw=True,
            export_title="Bonds held"),
        Col("sold", "Sold", 70, "right", numeric=True, export_raw=True,
            fmt=lambda v, r: str(v) if v else "-"),
        Col("won", "Won", 70, "right", numeric=True, export_raw=True),
        Col("location", "Location", 130, fmt=dash),
        Col("price", "Price (Rs)", 110, "right"),
        Col("purchase_date", "Purchased", 110, fmt=dash),
        Col("note", "Note", 220, fmt=lambda v, r: v or ""),
    ]

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        header = PageHeader(
            "Copies (books)",
            "A copy is one book or batch of bonds. Each bond keeps its position in the copy, so a "
            "win can tell you exactly where to look. Copies can differ in size and in numbers.")
        self.add_button = header.add_action(button("Add copies...", "primary"))
        self.view_button = header.add_action(button("View bonds"))
        self.sell_button = header.add_action(button("Sell copy...",
                                                    tooltip="Sell the bonds of the selected copy "
                                                            "(or some of them)"))
        self.highlight_button = header.add_action(highlight_button(self, self._highlight))
        self.rename_button = header.add_action(button("Edit"))
        self.bulk_edit_button = header.add_action(
            button("Bulk Edit", "primary",
                   tooltip="Change the price of all selected copies at once"))
        self.delete_button = header.add_action(button("Delete", "danger"))
        self.add_button.clicked.connect(lambda: actions.add_bonds(self.ctx, self, 0))
        self.view_button.clicked.connect(self._view)
        self.sell_button.clicked.connect(self._sell)
        self.rename_button.clicked.connect(self._rename)
        self.bulk_edit_button.clicked.connect(self._bulk_edit)
        self.delete_button.clicked.connect(self._delete)
        self.root.addWidget(header)

        self.panel = TablePanel(self.COLUMNS, export_name="copies", sheet_name="Copies",
                                row_style=copy_row_style,
                                placeholder="Search copies ...",
                                empty_text="No copies yet.\nClick 'Add copies...' to create a book "
                                           "or batch of bonds.")
        self.panel.selection_changed.connect(self._update_buttons)
        self.panel.row_activated.connect(lambda row: self._view())
        self.root.addWidget(self.panel, 1)

    def refresh(self) -> None:
        rows = self.db.list_copies()
        for row in rows:
            row["price"] = _price(row)
        self.panel.set_rows(rows)
        self._update_buttons()

    def _selected(self) -> dict | None:
        rows = self.panel.selected_rows()
        return rows[0] if len(rows) == 1 else None

    def _update_buttons(self) -> None:
        one = self._selected() is not None
        for widget in (self.view_button, self.rename_button):
            widget.setEnabled(one)
        copy = self._selected()
        self.sell_button.setEnabled(bool(copy and copy["bonds"]))
        self.delete_button.setEnabled(bool(self.panel.selected_rows()))
        self.bulk_edit_button.setEnabled(bool(self.panel.selected_rows()))
        self.highlight_button.setEnabled(bool(self.panel.selected_rows()))

    def _view(self) -> None:
        copy = self._selected()
        if copy:
            CopyContentsDialog(self.ctx, copy["id"], self).exec()

    def _sell(self) -> None:
        copy = self._selected()
        if copy is None:
            return
        bonds = self.db.list_bonds(copy_id=copy["id"], sold=False)
        if bonds:
            actions.sell_bonds(self.ctx, self, bonds)

    def _highlight(self, colour) -> None:
        rows = self.panel.selected_rows()
        if rows and self.ctx.guard(self, "change the colour"):
            self.db.set_highlight("copies", [r["id"] for r in rows], colour)
            self.ctx.changed()

    def _rename(self) -> None:
        copy = self._selected()
        if copy and not self.ctx.guard(self, "edit this copy"):
            return
        if copy and EditCopyDialog(self.ctx, copy["id"], self).exec():
            self.ctx.changed()

    def _bulk_edit(self) -> None:
        rows = self.panel.selected_rows()
        if not rows:
            QMessageBox.information(self, "Bulk Edit", "Select at least one copy.")
            return
        if not self.ctx.guard(self, "bulk edit copies"):
            return
        dialog = BulkEditCopiesDialog(self.ctx, rows, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            info = dialog.result_info
            self.ctx.changed()
            message = (f"{info['copies']:,} copy/copies updated: "
                       f"{info['updated']:,} bond(s) changed.")
            if info["sold_skipped"]:
                message += f" {info['sold_skipped']:,} sold bond(s) were left as sold."
            QMessageBox.information(self, "Bulk Edit", message)
            # Bonds with a new price can match the draws of that price: look again.
            self.ctx.offer_review(self, self.ctx.run_agent("bonds"))

    def _delete(self) -> None:
        rows = self.panel.selected_rows()
        if not rows:
            return
        if not self.ctx.guard(self, "delete copies"):
            return
        names = ", ".join(r["name"] for r in rows[:3]) + (" ..." if len(rows) > 3 else "")
        bonds = sum(r["bonds"] for r in rows)
        sold = sum(r["sold"] for r in rows)
        box = QMessageBox(QMessageBox.Icon.Warning, "Delete copies",
                          f"Delete {len(rows)} copy/copies ({names})?",
                          QMessageBox.StandardButton.NoButton, self)
        box.setInformativeText(
            f"They hold {bonds:,} bond(s)" + (f" and {sold:,} sold bond(s)" if sold else "")
            + ". You can delete the bonds too, or keep them as loose bonds without a copy or "
              "position. The details of anything you sold stay on the Sales page.")
        delete_all = box.addButton("Delete copies and bonds", QMessageBox.ButtonRole.DestructiveRole)
        keep = box.addButton("Delete copies, keep bonds", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        chosen = box.clickedButton()
        if chosen not in (delete_all, keep):
            return
        for row in rows:
            self.db.delete_copy(row["id"], delete_bonds=chosen is delete_all)
        self.ctx.changed()
        self.ctx.status.emit(f"{len(rows)} copy/copies deleted.")
