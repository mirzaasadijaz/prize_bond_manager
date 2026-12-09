"""Prize Bond Manager - start here:  python main.py"""
from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prize Bond Manager")
    parser.add_argument("--db", help="data file to use, e.g. my.db - a name without a folder is "
                                     "kept in the data folder (next to main.py when run from "
                                     "source; default: prize_bonds.db there)")
    parser.add_argument("--demo", action="store_true",
                        help="open a fresh demo database (demo.db in the data folder) filled "
                             "with fictional bonds, copies and a draw")
    parser.add_argument("--serve", action="store_true",
                        help="do not open the window: run the local checking API instead "
                             "(POST /check takes thousands of bonds in one request)")
    parser.add_argument("--host", default="127.0.0.1",
                        help="with --serve: address to listen on (default 127.0.0.1, this "
                             "computer only)")
    parser.add_argument("--port", type=int, default=8765, help="with --serve: port (default 8765)")
    parser.add_argument("--token", default=None,
                        help="with --serve: require 'Authorization: Bearer <token>' "
                             "(needed when --host is not this computer)")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    parser.add_argument("--smoke-test", action="store_true",
                        help="build check: open every page on a temporary demo database without "
                             "showing a window, then exit (0 = the program and its Qt files work)")
    parser.add_argument("--reset-pin", action="store_true",
                        help="forgot the PIN? take it away (editing and deleting stop asking), "
                             "then exit")
    args = parser.parse_args(argv)

    if args.version:
        from app import __version__
        print(__version__)
        return 0

    if args.smoke_test:
        return smoke_test()

    if args.reset_pin:
        from app.config import resolve_db_path
        from app.db import Database
        db = Database(resolve_db_path(args.db))
        db.clear_pin()
        db.close()
        print("The PIN is removed.")
        return 0

    if args.serve:                    # no window: Qt is not even imported
        from app.api.server import run
        from app.config import resolve_db_path
        run(resolve_db_path(args.db), host=args.host, port=args.port, token=args.token)
        return 0

    from PyQt6.QtWidgets import QApplication, QMessageBox

    from app import demo
    from app.config import APP_NAME, data_dir, resolve_db_path
    from app.db import Database, DatabaseInUseError
    from app.logsetup import configure_logging, install_excepthook, log
    from app.ui.context import AppContext
    from app.ui.main_window import MainWindow
    from app.ui.theme import STYLESHEET

    log_file = configure_logging(data_dir())
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("PrizeBondManager")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)

    def show_error(text: str) -> None:
        where = f"\n\nDetails were written to:\n{log_file}" if log_file else ""
        QMessageBox.critical(None, APP_NAME, "Something unexpected went wrong. A change that fails "
                                             "part-way is undone as a whole, so the data file "
                                             "stays consistent.\n\n"
                                             f"{text}{where}")

    install_excepthook(show_error)

    if args.demo:
        path = data_dir() / "demo.db"
    else:
        path = resolve_db_path(args.db)
    try:
        db = Database(path, lock=True)
        if args.demo:
            # only a demo file that no other window has open may be replaced
            db.close()
            path.unlink(missing_ok=True)
            db = Database(path, lock=True)
    except DatabaseInUseError as exc:
        QMessageBox.warning(None, APP_NAME, str(exc))
        return 1
    except Exception as exc:  # unreadable file, newer schema, no permission ...
        log.exception("The data file %s could not be opened", path)
        QMessageBox.critical(None, APP_NAME, f"The data file could not be opened:\n{path}\n\n{exc}")
        return 1
    if args.demo:
        demo.seed(db, with_sale=True)

    log.info("Started with data file %s", path)
    ctx = AppContext(db)
    window = MainWindow(ctx)
    window.show()
    ctx.run_agent("startup")          # silent unless it finds something; see the sidebar badge
    window.start_online_check()       # only if switched on, at most once a day, in the background
    code = app.exec()
    db.close()
    return code


def smoke_test() -> int:
    """Open the main window and every page on a throw-away demo database, then close.

    Used after packaging (``PrizeBondManager.exe --smoke-test``) to prove that Qt, its platform
    plugin, the styles and every module the pages import made it into the bundle.  Nothing is
    shown and no file outside a temporary folder is touched.
    """
    import os
    import tempfile
    from pathlib import Path

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    from app import demo
    from app.db import Database
    from app.processing.importer import load_records
    from app.ui.context import AppContext
    from app.ui.main_window import MainWindow
    from app.ui.theme import STYLESHEET

    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    with tempfile.TemporaryDirectory(prefix="pbm-smoke-") as folder:
        db = Database(Path(folder) / "smoke.db", lock=True)
        demo.seed(db, with_sale=True)
        window = MainWindow(AppContext(db))
        for key in window.pages:
            window.show_page(key)
            app.processEvents()
        sample = Path(folder) / "sample.csv"            # the file readers are bundled too
        sample.write_text("Bond Number,Denomination\n100001,750\n", encoding="utf-8")
        if len(load_records(sample).records) != 1:
            print("smoke test failed: the CSV reader did not find the bond")
            return 1
        pending = db.pending_count()
        window.close()
        db.close()
    print(f"smoke test ok: {len(window.pages)} pages opened, {pending} pending win(s) found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
