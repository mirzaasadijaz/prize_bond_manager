"""Capture README screenshots of the real application, filled with fictional demo data.

    python tools/capture_screenshots.py                  # writes docs/screenshots/*.png
    QT_QPA_PLATFORM=offscreen python tools/capture_screenshots.py   # no display needed

The windows are the program's own widgets (``MainWindow``, ``ImportDialog``, ``WinReportDialog``)
rendered by Qt - nothing is drawn or edited by hand.  The data is the ``--demo`` data set plus
one approved win, in a temporary database that is deleted afterwards; no real bond numbers or
personal details are involved.  With the ``offscreen`` platform Qt renders the Fusion style used
on every platform, so the look matches the app apart from the operating system's fonts and title
bar (which is not part of the capture).
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(ROOT / "docs" / "screenshots"))
    parser.add_argument("--scale", type=float, default=1.0,
                        help="device pixel ratio of the pictures (2 = sharper, larger files)")
    args = parser.parse_args(argv)
    if args.scale != 1.0:
        os.environ["QT_SCALE_FACTOR"] = str(args.scale)

    from PyQt6.QtWidgets import QApplication

    from app import demo
    from app.db import Database
    from app.ui import actions
    from app.ui.context import AppContext
    from app.ui.dialogs.import_dialog import ImportDialog
    from app.ui.dialogs.win_report import WinReportDialog
    from app.ui.main_window import MainWindow
    from app.ui.theme import STYLESHEET

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    actions.show_win_report = lambda *a, **k: None          # no pop-up while approving below

    def settle() -> None:
        for _ in range(5):
            app.processEvents()

    def save(widget, name: str) -> None:
        settle()
        path = out / f"{name}.png"
        if not widget.grab().save(str(path)):
            raise SystemExit(f"could not write {path}")
        print(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path)

    with tempfile.TemporaryDirectory(prefix="pbm-shots-") as folder:
        db = Database(Path(folder) / "demo.db")
        demo.seed(db, with_sale=True)
        # approve the two bonds holding the drawn number 100056 (Copy 1 and Copy 5), and leave
        # the other matches waiting, so both the Win List and Pending Wins have rows
        first = next(p for p in db.list_pending() if p["bond_number"] == "100056")
        db.approve_pending([first["pending_id"]])
        ctx = AppContext(db)

        window = MainWindow(ctx)
        window.resize(1360, 840)
        window.show()
        for key, name in [("dashboard", "1-dashboard"), ("pending", "3-pending-wins"),
                          ("wins", "4b-win-list"), ("bonds", "5-my-bonds")]:
            window.show_page(key)
            save(window, name)

        os.chdir(ROOT)                    # a short, relative path in the dialog's file box
        dialog = ImportDialog(ctx, window, str(Path("sample_data") / "bonds_with_copies.csv"))
        dialog.resize(1000, 720)
        dialog.show()
        save(dialog, "2-import-preview")
        dialog.close()

        wins = [w for w in db.list_wins() if w["bond_number"] == "100056"]
        report = WinReportDialog(wins, "Win report", parent=window)
        report.resize(900, 700)
        report.show()
        save(report, "4-win-report")
        report.close()
        window.close()
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
