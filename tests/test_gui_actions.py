"""Headless tests: File -> Export everything (Excel / CSV folder) and Back up database."""
import os
from datetime import date
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QMessageBox  # noqa: E402

from app.db import Database  # noqa: E402
from app.processing import exporter  # noqa: E402
from app.ui import actions  # noqa: E402
from app.ui.context import AppContext  # noqa: E402

from .conftest import numbers  # noqa: E402
from .test_agent import add_draw, win  # noqa: E402
from .test_gui_smoke import qapp  # noqa: E402,F401  (fixture)

EXPECTED_SHEETS = ["All bonds", "Bonds Rs 750", "Copies", "Sales", "Sold bonds", "Pending wins",
                   "Win list", "Draws", "Winning numbers", "Activity log"]


@pytest.fixture
def ctx(qapp, tmp_path):
    db = Database(tmp_path / "live.db")
    db.add_copy("Copy 7", numbers("000120-000129"), 750, "2025-01-01")        # leading zeros!
    add_draw(db, [win("000123", amount=1500000)], location="Lahore")
    context = AppContext(db)
    context.run_agent("x", force=True)
    context.agent.approve_all()
    yield context
    db.close()


def save_to(monkeypatch, path):
    monkeypatch.setattr(actions, "pick_save_file", lambda *a, **k: path)


# ------------------------------------------------------------------ Export everything
def test_export_to_excel_writes_every_list_and_keeps_leading_zeros(ctx, tmp_path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    target = tmp_path / "all.xlsx"
    save_to(monkeypatch, target)
    actions.export_everything(ctx, None)
    book = openpyxl.load_workbook(target)
    assert book.sheetnames == EXPECTED_SHEETS
    bonds = book["All bonds"]
    header = [c.value for c in bonds[1]]
    numbers_written = [row[header.index("Bond number")].value for row in bonds.iter_rows(min_row=2)]
    assert "000123" in numbers_written and all(isinstance(n, str) for n in numbers_written)
    wins = book["Win list"]
    assert [c.value for c in wins[2]][[c.value for c in wins[1]].index("Bond number")] == "000123"
    kind, title, text = QMessageBox.shown[-1]
    assert (kind, title) == ("information", "Export complete")
    assert "10 sheets" in text and "winning numbers" in text and str(target) in text


def test_export_to_csv_files_writes_one_file_per_list(ctx, tmp_path, monkeypatch):
    monkeypatch.setattr(actions.QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: str(tmp_path)))
    actions.export_everything(ctx, None, csv_folder=True)
    folder = tmp_path / f"prize_bonds_{date.today().isoformat()}"
    assert sorted(p.stem for p in folder.glob("*.csv")) == sorted(EXPECTED_SHEETS)
    raw = (folder / "All bonds.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"000123" in raw        # BOM + leading zeros
    assert QMessageBox.shown[-1][:2] == ("information", "Export complete")
    assert "10 CSV files" in QMessageBox.shown[-1][2]


def test_an_empty_database_can_be_exported_too(qapp, tmp_path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    empty = AppContext(Database(":memory:"))
    target = tmp_path / "empty.xlsx"
    save_to(monkeypatch, target)
    actions.export_everything(empty, None)
    assert QMessageBox.shown[-1][:2] == ("information", "Export complete")
    assert "All bonds" in openpyxl.load_workbook(target).sheetnames


def test_cancelling_an_export_writes_nothing(ctx, tmp_path, monkeypatch):
    save_to(monkeypatch, None)
    shown = len(QMessageBox.shown)
    actions.export_everything(ctx, None)
    monkeypatch.setattr(actions.QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: ""))
    actions.export_everything(ctx, None, csv_folder=True)
    assert len(QMessageBox.shown) == shown and list(tmp_path.glob("*.xlsx")) == []


def test_a_file_open_in_another_program_is_explained(ctx, tmp_path, monkeypatch):
    save_to(monkeypatch, tmp_path / "all.xlsx")

    def locked(*args, **kwargs):
        raise PermissionError("[Errno 13] Permission denied")
    monkeypatch.setattr(exporter, "write_workbook", locked)
    actions.export_everything(ctx, None)
    kind, title, text = QMessageBox.shown[-1]
    assert (kind, title) == ("warning", "Export failed") and "open in another program" in text


# ------------------------------------------------------------------ Back up database
def test_backup_writes_a_complete_copy(ctx, tmp_path, monkeypatch):
    target = tmp_path / "my_backup.db"
    save_to(monkeypatch, target)
    actions.backup_database(ctx, None)
    kind, title, text = QMessageBox.shown[-1]
    assert (kind, title) == ("information", "Backup complete") and str(target) in text
    copy = Database(target)
    try:
        assert [b["number"] for b in copy.list_bonds()][:3] == ["000120", "000121", "000122"]
        assert [w["bond_number"] for w in copy.list_wins()] == ["000123"]
    finally:
        copy.close()


def test_choosing_the_data_file_as_the_backup_is_refused_instead_of_freezing(ctx, monkeypatch):
    save_to(monkeypatch, Path(ctx.db.path))                             # the user picks the live file
    actions.backup_database(ctx, None)
    kind, title, text = QMessageBox.shown[-1]
    assert (kind, title) == ("warning", "Backup failed")
    assert "data file the program is using" in text
    assert len(ctx.db.list_wins()) == 1                                 # and the data is intact


def test_a_backup_into_a_missing_folder_is_reported(ctx, tmp_path, monkeypatch):
    save_to(monkeypatch, tmp_path / "no" / "such" / "folder" / "b.db")
    actions.backup_database(ctx, None)
    assert QMessageBox.shown[-1][:2] == ("warning", "Backup failed")


def test_cancelling_a_backup_does_nothing(ctx, tmp_path, monkeypatch):
    save_to(monkeypatch, None)
    shown = len(QMessageBox.shown)
    actions.backup_database(ctx, None)
    assert len(QMessageBox.shown) == shown
