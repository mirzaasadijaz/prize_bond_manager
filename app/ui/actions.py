"""Actions that more than one page or menu can start (add, import, export, backup)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from PyQt6.QtWidgets import QFileDialog

from ..db import BackupError
from ..db.core import SCHEMA_VERSION
from ..processing import exporter
from .context import AppContext
from .dialogs.add_bonds import AddBondsDialog
from .dialogs.import_dialog import ImportDialog
from .dialogs.sale_dialog import SaleDialog
from .dialogs.win_report import WinReportDialog
from .widgets import confirm, info, last_dir, pick_open_file, pick_save_file, remember_dir, warn

BACKUP_FILTER = "Backups and data files (*.db *.bak *.sqlite);;All files (*)"


def add_bonds(ctx: AppContext, parent, start_tab: int = 0) -> None:
    if not ctx.guard(parent, "add bonds"):
        return
    dialog = AddBondsDialog(ctx, parent, start_tab)
    if dialog.exec() and dialog.result:
        ctx.after_bonds_added(parent, dialog.result, "Bonds added")


def import_file(ctx: AppContext, parent, path: str | None = None) -> None:
    if not ctx.guard(parent, "import bonds"):
        return
    dialog = ImportDialog(ctx, parent, path)
    if dialog.exec() and dialog.result:
        ctx.after_bonds_added(parent, dialog.result, "Import finished")


def sell_bonds(ctx: AppContext, parent, bonds: list[dict] | None = None) -> int | None:
    """Open the sale dialog (optionally with bonds already chosen); returns the new sale's id."""
    dialog = SaleDialog(ctx, parent, bonds)
    if not dialog.exec() or dialog.sale_id is None:
        return None
    sale = ctx.db.get_sale(dialog.sale_id)
    ctx.changed()
    ctx.status.emit(f"Sale recorded: {sale['bonds']:,} bond(s) for Rs {sale['total_amount']:,}. "
                    "They are now shown as sold.")
    return dialog.sale_id


def show_win_report(parent, wins: list[dict], title: str = "Win report", intro: str = "") -> None:
    if wins:
        WinReportDialog(wins, title, intro, parent).exec()


def export_everything(ctx: AppContext, parent, csv_folder: bool = False) -> None:
    """Every list in the app: one Excel workbook, or one CSV file per list in a folder."""
    stamp = date.today().isoformat()
    try:
        sheets = exporter.collect_all(ctx.db)
        if csv_folder:
            folder = QFileDialog.getExistingDirectory(parent, "Choose a folder for the CSV files",
                                                      last_dir())
            if not folder:
                return
            remember_dir(Path(folder))
            written = exporter.write_csv_folder(
                Path(folder) / f"prize_bonds_{stamp}", sheets)
            info(parent, "Export complete", f"{len(written)} CSV files saved in:\n"
                 f"{written[0].parent}")
        else:
            target = pick_save_file(parent, "Export everything to Excel",
                                    f"prize_bonds_{stamp}.xlsx", "Excel workbook (*.xlsx)")
            if target is None:
                return
            exporter.write_workbook(target, sheets)
            info(parent, "Export complete",
                 f"{len(sheets)} sheets (all bonds, bonds by price, copies, sales, sold bonds, "
                 "pending wins, win list, draws, winning numbers, activity log) saved to:\n"
                 f"{target}")
    except PermissionError:
        warn(parent, "Export failed", "A file could not be written. Is it open in another program?")
    except Exception as exc:  # noqa: BLE001
        warn(parent, "Export failed", str(exc))


def backup_database(ctx: AppContext, parent) -> None:
    target = pick_save_file(parent, "Back up the database",
                            f"prize_bonds_backup_{date.today().isoformat()}.db",
                            "SQLite database (*.db)")
    if target is None:
        return
    try:
        ctx.db.backup_to(target)
    except Exception as exc:  # noqa: BLE001
        warn(parent, "Backup failed", str(exc))
        return
    info(parent, "Backup complete", f"A complete copy of your data was saved to:\n{target}")


def _holds(counts: dict) -> str:
    return (f"{counts['bonds']:,} bond(s) in {counts['copies']:,} copy(ies), "
            f"{counts['draws']:,} draw(s), {counts['wins']:,} win(s) and "
            f"{counts['sales']:,} sale(s)")


def restore_backup(ctx: AppContext, parent) -> None:
    """Replace everything in the program with a backup made by 'Back up database...'.

    The file is checked first, the user sees what is replaced by what, and a copy of the
    current data is kept next to the data file so the restore can be undone.
    """
    if not ctx.guard(parent, "restore a backup"):
        return
    path = pick_open_file(parent, "Restore from a backup", BACKUP_FILTER)
    if path is None:
        return
    if ctx.db.is_data_file(path):
        warn(parent, "Cannot restore this file", "That is the data file the program is using "
                                                 "right now. Choose a backup file instead.")
        return
    try:
        found = ctx.db.inspect_backup(path)
    except BackupError as exc:
        warn(parent, "Cannot restore this file", str(exc))
        return
    upgrade = ("\n\nThis backup was made by an older version of the program; it is upgraded "
               "while it is restored." if found["version"] < SCHEMA_VERSION else "")
    if not confirm(
            parent, "Restore from backup",
            f"This backup was saved on {found['saved']} and holds {_holds(found)}.\n\n"
            f"Right now the program holds {_holds(ctx.db.counts())}.\n\n"
            "Restoring REPLACES everything in the program with the backup (the PIN too, if the "
            "backup has another one). A copy of your current data is kept next to the data file "
            f"first, so you can go back.{upgrade}", yes="Restore", danger=True):
        return
    try:
        result = ctx.db.restore_from(path)
    except Exception as exc:  # noqa: BLE001
        warn(parent, "Restore failed", f"{exc}\n\nYour data was not changed.")
        return
    ctx.changed()
    ctx.status.emit(f"Backup restored: {result['bonds']:,} bond(s), {result['draws']:,} draw(s), "
                    f"{result['wins']:,} win(s).")
    kept = (f"\n\nThe data as it was before is kept in:\n{result['safety_copy']}"
            if result["safety_copy"] else "")
    info(parent, "Backup restored", f"Your data is now the backup saved on {result['saved']}."
                                    f"{kept}")
