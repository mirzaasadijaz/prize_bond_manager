"""Edit shared fields across multiple copies (currently: the price)."""

from __future__ import annotations

from PyQt6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QVBoxLayout

from ...db import DuplicateBondError
from ..context import AppContext
from ..widgets import button, label, warn
from .common import DenominationBox


class BulkEditCopiesDialog(QDialog):
    def __init__(self, ctx: AppContext, copies: list[dict], parent=None):
        super().__init__(parent)

        self.ctx = ctx
        self.db = ctx.db
        self.copy_ids = [c["id"] for c in copies]
        self.result_info: dict = {}

        held = sum(c["bonds"] for c in copies)
        sold = sum(c["sold"] for c in copies)

        self.setWindowTitle(f"Bulk Edit - {len(copies):,} copies")
        self.setMinimumWidth(460)

        self.price = DenominationBox(extra=self.db.denominations())
        first = copies[0]["min_denomination"] if copies else None
        if first is not None:
            self.price.set_value(first)

        form = QFormLayout()
        form.addRow("New price (Rs)", self.price)

        text = (
            f"Set the price of {held:,} held bond(s) in {len(copies):,} "
            "selected copies."
        )
        if sold:
            text += (
                f" {sold:,} sold bond(s) keep the price they were sold at."
            )

        note = label(
            "Every held bond in the selected copies gets the new price. "
            "Matches waiting for approval for draws of a different price are removed, "
            "and the win-checking agent then checks the new price against your draws.",
            "muted",
            wrap=True,
        )

        save = button("Update copies", "primary")
        save.clicked.connect(self._save)

        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)

        footer = QHBoxLayout()
        footer.addStretch(1)
        footer.addWidget(cancel)
        footer.addWidget(save)

        layout = QVBoxLayout(self)
        layout.addWidget(label(text, wrap=True))
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addLayout(footer)

    def _save(self) -> None:
        price = self.price.value()

        if price is None:
            warn(self, "Cannot update copies", "Enter a valid price.")
            return

        try:
            self.result_info = self.db.bulk_update_copy_price(
                self.copy_ids, price
            )
        except (DuplicateBondError, ValueError) as exc:
            warn(self, "Cannot update copies", str(exc))
            return

        self.price.remember()
        self.accept()
