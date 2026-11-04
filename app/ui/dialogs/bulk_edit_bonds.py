"""Edit shared fields across multiple bonds."""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from ...db import DuplicateBondError
from ...db.core import KEEP
from ..context import AppContext
from ..widgets import button, label, warn
from .common import DateField, LocationField


class BulkEditBondsDialog(QDialog):
    def __init__(
        self,
        ctx: AppContext,
        bond_ids: list[int],
        parent=None,
    ):
        super().__init__(parent)

        self.ctx = ctx
        self.db = ctx.db
        self.bond_ids = bond_ids
        self.updated_count = 0

        self.setWindowTitle(f"Bulk Edit — {len(bond_ids):,} bonds")
        self.setMinimumWidth(480)

        # Checkboxes determine which fields will be updated.
        self.copy_check = QCheckBox("Update")
        self.purchase_check = QCheckBox("Update")
        self.location_check = QCheckBox("Update")
        self.last_prize_check = QCheckBox("Update")

        # Destination copy.
        self.copy_combo = QComboBox()
        self.copy_combo.addItem("None (loose bond)", None)

        for copy in self.db.list_copies():
            self.copy_combo.addItem(
                f"{copy['name']} ({copy['size']} positions)",
                copy["id"],
            )

        # Editable fields.
        self.purchase_date = DateField()
        self.location = LocationField(self.db)
        self.last_prize_date = DateField()

        # Disable fields until their Update checkbox is selected.
        self.copy_combo.setEnabled(False)
        self.purchase_date.setEnabled(False)
        self.location.setEnabled(False)
        self.last_prize_date.setEnabled(False)

        self.copy_check.toggled.connect(self.copy_combo.setEnabled)
        self.purchase_check.toggled.connect(self.purchase_date.setEnabled)
        self.location_check.toggled.connect(self.location.setEnabled)
        self.last_prize_check.toggled.connect(
            self.last_prize_date.setEnabled
        )

        form = QFormLayout()

        form.addRow(
            "Destination copy",
            self._field_row(self.copy_check, self.copy_combo),
        )
        form.addRow(
            "Purchase date",
            self._field_row(self.purchase_check, self.purchase_date),
        )
        form.addRow(
            "Location",
            self._field_row(self.location_check, self.location),
        )
        form.addRow(
            "Last prize date",
            self._field_row(self.last_prize_check, self.last_prize_date),
        )

        note = label(
            "Only ticked fields are changed. To clear a date tick Unknown; to clear "
            "the location leave it empty. Bonds moved to a copy are added after the "
            "bonds already in it. The win-checking agent then looks again.",
            "muted",
            wrap=True,
        )

        save = button("Update bonds", "primary")
        save.clicked.connect(self._save)

        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)

        footer = QHBoxLayout()
        footer.addStretch(1)
        footer.addWidget(cancel)
        footer.addWidget(save)

        layout = QVBoxLayout(self)
        layout.addWidget(
            label(
                f"Update {len(bond_ids):,} selected bonds",
                wrap=True,
            )
        )
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addLayout(footer)

    @staticmethod
    def _field_row(check: QCheckBox, widget: QWidget) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(check)
        layout.addWidget(widget, 1)
        return row

    def _save(self) -> None:
        # KEEP means the database must leave that field unchanged.
        copy_id = (
            self.copy_combo.currentData()
            if self.copy_check.isChecked()
            else KEEP
        )

        purchase_date = (
            self.purchase_date.value()
            if self.purchase_check.isChecked()
            else KEEP
        )

        location = (
            self.location.value()
            if self.location_check.isChecked()
            else KEEP
        )

        last_prize_date = (
            self.last_prize_date.value()
            if self.last_prize_check.isChecked()
            else KEEP
        )

        try:
            updated = self.db.bulk_update_bonds(
                self.bond_ids,
                copy_id=copy_id,
                purchase_date=purchase_date,
                location=location,
                last_prize_date=last_prize_date,
            )

        except (DuplicateBondError, ValueError) as exc:
            warn(self, "Cannot update bonds", str(exc))
            return

        self.updated_count = updated
        self.accept()