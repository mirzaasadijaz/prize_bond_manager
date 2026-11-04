"""Headless tests: the Win report window - Save report (HTML / text / Excel / CSV) and Copy as text."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton  # noqa: E402

from app.db import Database  # noqa: E402
from app.processing.agent import WinAgent  # noqa: E402
from app.ui.dialogs import win_report  # noqa: E402
from app.ui.dialogs.win_report import WinReportDialog, save_report  # noqa: E402

from .conftest import numbers  # noqa: E402
from .test_agent import add_draw, win  # noqa: E402
from .test_gui_smoke import qapp  # noqa: E402,F401  (fixture)


@pytest.fixture
def wins(qapp):
    """One approved win: bond 000123 (leading zeros!) in 'Copy 7', position 4 of 10."""
    db = Database(":memory:")
    db.add_copy("Copy 7", numbers("000120-000129"), 750, "2025-01-01")
    add_draw(db, [win("000123", amount=1500000)], location="Lahore")
    agent = WinAgent(db)
    agent.scan()
    agent.approve_all()
    yield db.list_wins()
    db.close()


def choose(monkeypatch, target):
    monkeypatch.setattr(win_report, "pick_save_file", lambda *args, **kwargs: target)


def test_an_html_report_has_the_copy_and_the_position(wins, tmp_path, monkeypatch):
    target = tmp_path / "report.html"
    choose(monkeypatch, target)
    save_report(None, wins)
    html = target.read_text(encoding="utf-8")
    assert "<html" in html.lower()
    assert all(text in html for text in ("000123", "Copy 7", "000120", "Lahore"))
    assert QMessageBox.shown[-1][:2] == ("information", "Report saved")


def test_a_text_report_says_where_the_bond_is_in_its_copy(wins, tmp_path, monkeypatch):
    target = tmp_path / "report.txt"
    choose(monkeypatch, target)
    save_report(None, wins)
    text = target.read_text(encoding="utf-8")
    assert "Winning number 000123 (Rs 750)" in text
    assert "1st bond number of this copy : 000120" in text
    assert "Position in this copy        : 4 of 10" in text


def test_an_excel_report_keeps_the_leading_zeros(wins, tmp_path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    target = tmp_path / "report.xlsx"
    choose(monkeypatch, target)
    save_report(None, wins)
    sheet = openpyxl.load_workbook(target).active
    header = [c.value for c in sheet[1]]
    row = dict(zip(header, [c.value for c in sheet[2]]))
    assert row["Bond number"] == "000123" and isinstance(row["Bond number"], str)
    assert (row["Copy (book)"], row["1st bond number of copy"], row["Position in copy"]) == (
        "Copy 7", "000120", 4)
    assert row["Prize amount"] == 1500000


def test_a_csv_report_opens_correctly_in_excel(wins, tmp_path, monkeypatch):
    target = tmp_path / "report.csv"
    choose(monkeypatch, target)
    save_report(None, wins)
    raw = target.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")                         # UTF-8 with BOM
    text = raw.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("Draw date,Draw,Bond number")
    assert "000123" in text and "Copy 7" in text


def test_the_extension_decides_the_format_whatever_its_case(wins, tmp_path, monkeypatch):
    target = tmp_path / "REPORT.TXT"
    choose(monkeypatch, target)
    save_report(None, wins)
    assert target.read_text(encoding="utf-8").startswith("PRIZE BOND WIN REPORT")


@pytest.mark.parametrize("name", ["report.pdf", "report.docx", "report"])
def test_an_unknown_extension_is_explained_and_no_file_is_written(wins, tmp_path, monkeypatch,
                                                                  name):
    target = tmp_path / name
    choose(monkeypatch, target)
    save_report(None, wins)
    kind, title, text = QMessageBox.shown[-1]
    assert (kind, title) == ("warning", "Could not save the report")
    assert ".html, .txt, .xlsx or .csv" in text
    assert not target.exists()


def test_a_folder_that_does_not_exist_is_reported_not_raised(wins, tmp_path, monkeypatch):
    choose(monkeypatch, tmp_path / "missing" / "report.html")
    save_report(None, wins)
    assert QMessageBox.shown[-1][:2] == ("warning", "Could not save the report")


def test_cancelling_the_file_dialog_does_nothing(wins, tmp_path, monkeypatch):
    choose(monkeypatch, None)
    shown_before = len(QMessageBox.shown)
    save_report(None, wins)
    assert len(QMessageBox.shown) == shown_before and list(tmp_path.iterdir()) == []


def test_copy_as_text_puts_the_report_on_the_clipboard(wins, qapp):
    QApplication.clipboard().setText("something else")
    dialog = WinReportDialog(wins, "Win report")
    dialog._copy()
    text = QApplication.clipboard().text()
    assert text.startswith("PRIZE BOND WIN REPORT") and "Winning number 000123" in text


def test_the_window_shows_the_report_and_its_buttons_save_it(wins, tmp_path, monkeypatch):
    dialog = WinReportDialog(wins, "Win report", intro="One win")
    assert "000123" in dialog.browser.toPlainText() and "Copy 7" in dialog.browser.toPlainText()
    target = tmp_path / "from_the_button.txt"
    choose(monkeypatch, target)
    save = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Save report...")
    save.click()
    assert target.exists() and "000123" in target.read_text(encoding="utf-8")
