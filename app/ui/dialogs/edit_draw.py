"""Edit draw: correct the date, price, name or location of a recorded draw."""
from __future__ import annotations

from PyQt6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QLineEdit, QVBoxLayout

from ...db import DrawError
from ..context import AppContext
from ..widgets import button, label, warn
from .common import DateField, DenominationBox, LocationField

FIELD_NAMES = {"draw_date": "date", "denomination": "price", "label": "name",
               "location": "location"}


def describe_change(info: dict) -> str:
    """One sentence about what a saved edit did (for the status bar)."""
    names = ", ".join(FIELD_NAMES[field] for field in info["changed"])
    text = f"Draw updated ({names})."
    if info["pending_removed"]:
        text += (f" {info['pending_removed']:,} waiting match(es) no longer applied and "
                 "were removed.")
    if info["wins_updated"]:
        text += f" {info['wins_updated']:,} approved win(s) now show the correction."
    return text


class EditDrawDialog(QDialog):
    """Correct a recorded draw (its winning numbers are edited elsewhere).

    ``result_info`` holds what the saved change did: ``changed`` (the fields), ``pending_removed``
    (waiting matches that no longer apply) and ``wins_updated`` (approved wins that follow).
    """

    def __init__(self, ctx: AppContext, draw_id: int, parent=None):
        super().__init__(parent)
        self.db, self.draw_id = ctx.db, draw_id
        draw = self.db.get_draw(draw_id)
        if draw is None:
            raise ValueError("That draw no longer exists.")
        self.result_info: dict = {"changed": [], "pending_removed": 0, "wins_updated": 0}
        self.setWindowTitle("Edit draw")
        self.setMinimumWidth(500)
        self.date = DateField(allow_unknown=False)
        self.date.set_value(draw["draw_date"])
        self.price = DenominationBox(extra=self.db.denominations(), allow_any=True)
        self.price.set_value(draw["denomination"])
        self.name = QLineEdit(draw["label"] or "")
        self.name.setPlaceholderText("optional, e.g. Draw #98")
        self.location = LocationField(self.db, "where the draw was held (optional)")
        self.location.set_value(draw["location"])
        form = QFormLayout()
        form.addRow("Draw date", self.date)
        form.addRow("Bond price (Rs)", self.price)
        form.addRow("Draw name", self.name)
        form.addRow("Location", self.location)
        save = button("Save", "primary")
        save.clicked.connect(self._save)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        footer = QHBoxLayout()
        footer.addStretch(1)
        footer.addWidget(cancel)
        footer.addWidget(save)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(label(
            "The winning numbers stay as they are. A new date or price removes waiting matches "
            "that no longer apply, and the agent then checks your bonds again. Approved wins "
            "keep their approval; their draw date and name follow the correction, and so does "
            "their location unless you changed it yourself. The price cannot change while "
            "approved wins are for bonds of another price.",
            "muted", wrap=True))
        layout.addLayout(footer)

    def _save(self) -> None:
        price = self.price.value()
        if price is None and not self.price.is_any:
            warn(self, "Cannot save", "Enter the bond price as a whole number of rupees, or "
                                      "choose 'Any denomination'.")
            return
        try:
            self.result_info = self.db.update_draw(
                self.draw_id, draw_date=self.date.value(), denomination=price,
                label=self.name.text(), location=self.location.text())
        except DrawError as exc:
            warn(self, "Cannot save", str(exc))
            return
        self.accept()
