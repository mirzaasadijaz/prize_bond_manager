"""Reliability and data-integrity checks added for the release: unreadable files, re-imports,
rollback, the approval audit trail, where data lives in a packaged build, the crash log, network
failures and the local API's Host check.  Fictional data and temporary files only; no network."""
from __future__ import annotations

import logging
import socket
import sys
import urllib.error

import pytest

from app import config, logsetup
from app.db import Database
from app.online import http
from app.online.http import FetchError, HttpClient, Response
from app.processing.importer import (ImportOptions, already_imported, commit, import_file,
                                     load_records, plan_groups)
from app.processing.parsers import ParseError

from .conftest import numbers


# ------------------------------------------------------------------ unreadable files
@pytest.mark.parametrize("name", ["junk.csv", "junk.tsv", "junk.txt"])
def test_a_binary_file_renamed_to_text_is_refused_with_a_clear_message(tmp_path, name):
    path = tmp_path / name
    path.write_bytes(b"PK\x03\x04\x00\x00binary\x00data\xff\xfe" * 50)
    with pytest.raises(ParseError, match="not a text file"):
        load_records(path)


@pytest.mark.parametrize("ending", ["\r", "\r\n", "mixed"])
def test_old_mac_and_mixed_line_endings_are_read(tmp_path, ending):
    path = tmp_path / "endings.csv"
    lines = ["Bond Number,Denomination", "100001,750", "100002,750", "100003,750"]
    text = ("\r".join(lines[:2]) + "\n" + "\r\n".join(lines[2:])) if ending == "mixed" \
        else ending.join(lines)
    path.write_bytes(text.encode("utf-8"))
    assert [r.display for r in load_records(path).records] == ["100001", "100002", "100003"]


def test_a_csv_the_csv_module_cannot_parse_is_a_parse_error_not_a_crash(tmp_path, monkeypatch):
    import csv

    from app.processing import parsers

    def broken_reader(*args, **kwargs):
        raise csv.Error("field larger than field limit")

    monkeypatch.setattr(parsers.csv, "reader", broken_reader)
    path = tmp_path / "huge.csv"
    path.write_text("Bond Number\n100001\n", encoding="utf-8")
    with pytest.raises(ParseError, match="huge.csv.*field limit"):
        load_records(path)


@pytest.mark.parametrize("name, kind", [("fake.xlsx", "Excel"), ("fake.docx", "Word")])
def test_damaged_office_files_say_what_may_be_wrong(tmp_path, name, kind):
    path = tmp_path / name
    path.write_bytes(b"this is not a zip archive at all")
    with pytest.raises(ParseError, match=f"Could not read the {kind}.*damaged"):
        load_records(path)


def test_an_empty_file_has_no_bonds_and_imports_nothing(db, tmp_path):
    path = tmp_path / "empty.csv"
    path.write_bytes(b"")
    assert load_records(path).records == []
    assert import_file(db, path, ImportOptions(default_denomination=100)).added == 0
    assert db.query("SELECT COUNT(*) AS n FROM bonds")[0]["n"] == 0


def test_bad_rows_are_reported_and_good_rows_still_read(tmp_path):
    path = tmp_path / "mixed.csv"
    path.write_text("Bond Number,Denomination,Date\n100001,abc,\nhello,750,\n"
                    "100002-100001000,750,\n100003,750,31/02/2025\n100004,750,2025-01-10\n",
                    encoding="utf-8")
    parsed = load_records(path)
    assert [r.display for r in parsed.records] == ["100003", "100004"]
    text = "\n".join(parsed.problems)
    assert "unreadable denomination 'abc'" in text
    assert "hello" in text
    assert "too large" in text
    assert "without a date" in text                     # 31/02 is not a date: kept, no date
    assert parsed.records[0].purchase_date is None
    assert parsed.records[1].purchase_date == "2025-01-10"


def test_utf16_csv_from_excel_is_read(tmp_path):
    path = tmp_path / "unicode.csv"
    path.write_bytes("Bond Number\tDenomination\n100001\t750\n".encode("utf-16"))
    assert [(r.display, r.denomination) for r in load_records(path).records] == [("100001", 750)]


# ------------------------------------------------------------------ duplicate imports
@pytest.fixture
def book_csv(tmp_path):
    path = tmp_path / "books.csv"
    path.write_text("Copy,Bond Number,Denomination\nBook A,100001,750\nBook A,100002,750\n"
                    "Book B,200001,750\n", encoding="utf-8")
    return path


def test_importing_the_same_file_twice_is_recognised(db, book_csv):
    options = ImportOptions()
    parsed = load_records(book_csv)
    assert already_imported(db, plan_groups(parsed, options), options) == []
    import_file(db, book_csv, options)
    assert already_imported(db, plan_groups(parsed, options), options) == ["Book A", "Book B"]


def test_a_file_with_other_numbers_under_the_same_copy_name_is_not_a_reimport(db, book_csv,
                                                                             tmp_path):
    import_file(db, book_csv)
    other = tmp_path / "other.csv"
    other.write_text("Copy,Bond Number,Denomination\nBook A,100001,750\nBook A,100003,750\n",
                     encoding="utf-8")
    options = ImportOptions()
    assert already_imported(db, plan_groups(load_records(other), options), options) == []


def test_reimport_check_needs_a_price_and_ignores_loose_bonds(db, tmp_path):
    path = tmp_path / "plain.csv"
    path.write_text("Bond Number\n100001\n100002\n", encoding="utf-8")
    parsed = load_records(path)
    loose = ImportOptions(mode="none", default_denomination=100)
    import_file(db, path, loose)
    assert already_imported(db, plan_groups(parsed, loose), loose) == []      # no copy to match
    no_price = ImportOptions(mode="single", copy_name="Plain")
    assert already_imported(db, plan_groups(parsed, no_price), no_price) == []


def test_reimport_check_counts_sold_bonds_of_the_copy(db, book_csv):
    import_file(db, book_csv)
    copy = next(c for c in db.list_copies() if c["name"] == "Book A")
    first = db.copy_bonds(copy["id"])[0]["id"]
    db.record_sale([first], "2026-01-05", "Buyer (fictional)", "", "", "", None)
    options = ImportOptions()
    assert "Book A" in already_imported(db, plan_groups(load_records(book_csv), options), options)


# ------------------------------------------------------------------ rollback
def test_a_failing_import_leaves_the_database_exactly_as_it_was(db, tmp_path, monkeypatch):
    db.add_copy("Existing", numbers("900001-900003"), 750, "2025-01-01")
    before = (db.counts(), db.list_activity())
    path = tmp_path / "three.csv"
    path.write_text("Copy,Bond Number,Denomination\nX,100001,750\nY,100002,750\nZ,100003,750\n",
                    encoding="utf-8")
    calls = {"n": 0}
    real = db.add_copy

    def fail_on_third(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("disk full (simulated)")
        return real(*args, **kwargs)

    monkeypatch.setattr(db, "add_copy", fail_on_third)
    options = ImportOptions()
    with pytest.raises(RuntimeError, match="simulated"):
        commit(db, plan_groups(load_records(path), options), options, "three.csv")
    assert (db.counts(), db.list_activity()) == before
    assert [c["name"] for c in db.list_copies()] == ["Existing"]


def test_a_file_with_a_bond_without_price_imports_nothing(db, tmp_path):
    path = tmp_path / "half.csv"
    path.write_text("Bond Number,Denomination\n100001,750\n100002,\n", encoding="utf-8")
    options = ImportOptions(mode="single", copy_name="Half")
    with pytest.raises(ValueError, match="no denomination"):
        commit(db, plan_groups(load_records(path), options), options)
    assert db.counts()["bonds"] == 0 and db.list_copies() == []


# ------------------------------------------------------------------ approval audit trail
def _last(db, action):
    return next(a["details"] for a in db.list_activity() if a["action"] == action)


def test_the_history_names_each_bond_that_was_approved_rejected_restored_or_reverted(seeded):
    db = seeded
    draw = db.add_draw("2026-10-01", 750, "Draw (fictional)", "Lahore")
    db.add_winning_numbers(draw, [(*numbers("100056")[0], "1st Prize", 1000),
                                  (*numbers("777777")[0], "2nd Prize", 500)])
    db.scan_for_matches(draw)
    pending = {p["bond_number"]: p["pending_id"] for p in db.list_pending()}
    db.reject_pending([pending["777777"]])
    assert "777777 (Rs 750, draw 2026-10-01)" in _last(db, "Pending wins rejected")
    db.restore_pending([pending["777777"]])
    assert "777777 (Rs 750, draw 2026-10-01)" in _last(db, "Pending wins restored")
    result = db.approve_pending(list(pending.values()))
    approved = _last(db, "Wins approved")
    assert "100056 (Rs 750, draw 2026-10-01)" in approved and "777777" in approved
    db.revert_wins(result.win_ids[:1])
    assert "(Rs 750, draw 2026-10-01)" in _last(db, "Wins reverted")


def test_a_match_that_cannot_be_approved_is_logged_with_its_reason(seeded):
    db = seeded
    draw = db.add_draw("2026-10-01", 750, "Draw (fictional)", "")
    db.add_winning_numbers(draw, [(*numbers("100056")[0], "1st Prize", 1000)])
    db.scan_for_matches(draw)
    [row] = db.list_pending()
    # the price changed behind the pending list's back (e.g. an older version, or a restore)
    db.conn.execute("UPDATE bonds SET denomination = 1500 WHERE id = ?", (row["bond_id"],))
    result = db.approve_pending([row["pending_id"]])
    assert result.win_ids == [] and len(result.rejected) == 1
    details = _last(db, "Pending wins dropped")
    assert "100056" in details and "denomination no longer matches" in details


def test_long_audit_lists_are_cut_short_with_a_count():
    from app.db.wins_repo import audit_list
    items = [str(n) for n in range(30)]
    text = audit_list(items, limit=25)
    assert text.startswith("0, 1, 2") and text.endswith("(+5 more)") and "25" not in text.split(", ")


# ------------------------------------------------------------------ where data lives
def test_source_runs_keep_data_next_to_main_py(monkeypatch, tmp_path):
    monkeypatch.delenv(config.DATA_DIR_ENV, raising=False)
    monkeypatch.delenv("PRIZE_BOND_DB", raising=False)
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setattr(config, "APP_DIR", tmp_path)
    assert config.data_dir() == tmp_path


def test_a_packaged_app_keeps_data_in_the_user_folder(monkeypatch, tmp_path):
    program = tmp_path / "Program Files" / "PrizeBondManager"
    program.mkdir(parents=True)
    monkeypatch.delenv(config.DATA_DIR_ENV, raising=False)
    monkeypatch.delenv("PRIZE_BOND_DB", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(config, "APP_DIR", program)
    monkeypatch.setattr(config, "user_data_dir", lambda: tmp_path / "LocalAppData" / "PBM")
    assert config.data_dir() == tmp_path / "LocalAppData" / "PBM"
    assert config.resolve_db_path(None) == tmp_path / "LocalAppData" / "PBM" / "prize_bonds.db"


def test_a_packaged_app_never_leaves_existing_data_next_to_the_exe_behind(monkeypatch, tmp_path):
    monkeypatch.delenv(config.DATA_DIR_ENV, raising=False)
    monkeypatch.delenv("PRIZE_BOND_DB", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(config, "APP_DIR", tmp_path)
    monkeypatch.setattr(config, "user_data_dir", lambda: tmp_path / "elsewhere")
    (tmp_path / config.DEFAULT_DB_NAME).write_bytes(b"")
    assert config.data_dir() == tmp_path


def test_portable_marker_and_environment_override(monkeypatch, tmp_path):
    monkeypatch.delenv("PRIZE_BOND_DB", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(config, "APP_DIR", tmp_path)
    monkeypatch.setattr(config, "user_data_dir", lambda: tmp_path / "elsewhere")
    monkeypatch.delenv(config.DATA_DIR_ENV, raising=False)
    (tmp_path / config.PORTABLE_MARKER).write_text("", encoding="utf-8")
    assert config.data_dir() == tmp_path
    monkeypatch.setenv(config.DATA_DIR_ENV, str(tmp_path / "chosen"))
    assert config.data_dir() == tmp_path / "chosen"
    assert config.resolve_db_path("my.db") == tmp_path / "chosen" / "my.db"


def test_user_data_dir_per_platform(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert config.user_data_dir() == tmp_path / "Local" / "PrizeBondManager"
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert config.user_data_dir() == tmp_path / "xdg" / "PrizeBondManager"


# ------------------------------------------------------------------ crash log
@pytest.fixture
def clean_logger():
    yield
    for handler in list(logsetup.log.handlers):
        logsetup.log.removeHandler(handler)
        handler.close()


def test_uncaught_errors_are_logged_and_shown_instead_of_ending_the_app(tmp_path, monkeypatch,
                                                                        clean_logger):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)       # restored after the test
    path = logsetup.configure_logging(tmp_path)
    assert path == tmp_path / "logs" / logsetup.LOG_FILE_NAME
    shown = []
    logsetup.install_excepthook(shown.append)
    try:
        raise ValueError("fictional failure")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    for handler in logsetup.log.handlers:
        handler.flush()
    assert shown == ["ValueError: fictional failure"]
    text = path.read_text(encoding="utf-8")
    assert "Unexpected error" in text and "fictional failure" in text and "Traceback" in text


def test_a_broken_message_box_does_not_break_the_error_handler(tmp_path, monkeypatch,
                                                               clean_logger):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    logsetup.configure_logging(tmp_path)

    def broken(text):
        raise RuntimeError("no display")

    logsetup.install_excepthook(broken)
    sys.excepthook(ValueError, ValueError("x"), None)            # must not raise


def test_an_unwritable_log_folder_means_no_log_not_no_program(tmp_path, clean_logger):
    blocker = tmp_path / "file"
    blocker.write_text("not a folder", encoding="utf-8")
    assert logsetup.configure_logging(blocker) is None
    logging.getLogger(logsetup.LOGGER_NAME).info("still fine")


# ------------------------------------------------------------------ network failures
@pytest.mark.parametrize("error", [
    urllib.error.URLError("Name or service not known"),
    socket.timeout("timed out"),
    ConnectionResetError("reset by peer"),
])
def test_network_errors_become_a_readable_fetch_error(monkeypatch, error):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(http.urllib.request, "urlopen", fail)
    with pytest.raises(FetchError, match="no connection"):
        http.network_transport("https://example.test/x", 1)


def test_an_http_error_answer_is_returned_as_a_status(monkeypatch):
    def refuse(*args, **kwargs):
        raise urllib.error.HTTPError("https://example.test/x", 404, "Not Found", None, None)

    monkeypatch.setattr(http.urllib.request, "urlopen", refuse)
    assert http.network_transport("https://example.test/x", 1).status == 404


def test_an_oversized_download_is_refused(monkeypatch):
    class Big:
        status = 200
        headers = {"Content-Type": "application/pdf"}

        def read(self, n):
            return b"x" * n

        def geturl(self):
            return "https://example.test/big.pdf"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(http.urllib.request, "urlopen", lambda *a, **k: Big())
    with pytest.raises(FetchError, match="unexpectedly large"):
        http.network_transport("https://example.test/big.pdf", 1)


def test_a_dropped_connection_is_retried_and_then_reported(monkeypatch):
    asked = []

    def flaky(url, timeout):
        asked.append(url)
        if len(asked) < 3:
            raise FetchError("no connection (reset)")
        return Response(200, b"ok", "text/plain", url)

    assert HttpClient(flaky, retries=2, pause=0).text("https://x.test/a") == "ok"
    asked.clear()
    with pytest.raises(FetchError, match="no connection"):
        HttpClient(flaky, retries=1, pause=0).get("https://x.test/a")
    assert len(asked) == 2


def test_too_many_requests_is_retried_but_explained(monkeypatch):
    replies = iter([Response(429, b""), Response(429, b"")])
    with pytest.raises(FetchError, match="429") as caught:
        HttpClient(lambda url, t: next(replies), retries=1, pause=0).get("https://x.test/a")
    assert caught.value.status == 429


def test_text_decoding_falls_back_safely():
    assert http.decode("café".encode("cp1252")) == "café"
    assert http.decode("ok".encode("utf-16"), "text/plain; charset=utf-16") == "ok"
    assert http.decode(b"\x81\x8d\x8f", "text/plain; charset=nonsense") == "\x81\x8d\x8f"


# ------------------------------------------------------------------ the local API's Host check
fastapi = pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from app.api.server import create_app, local_host_names  # noqa: E402


@pytest.fixture
def api_file(tmp_path):
    path = tmp_path / "api.db"
    db = Database(path)
    db.add_copy("Copy 1", numbers("100001-100010"), 750, "2025-01-10")
    db.close()
    return path


def test_the_api_refuses_requests_for_a_foreign_host_name(api_file):
    client = TestClient(create_app(api_file, allowed_hosts=local_host_names("127.0.0.1")),
                        base_url="http://127.0.0.1:8765")
    assert client.get("/health").status_code == 200
    assert client.get("/health", headers={"Host": "localhost:8765"}).status_code == 200
    rebound = client.post("/check", json={"bonds": ["100001"]},
                          headers={"Host": "evil.example:8765"})
    assert rebound.status_code == 400


def test_local_host_names_include_the_chosen_address():
    assert "127.0.0.1" in local_host_names("127.0.0.1")
    assert local_host_names("127.0.0.5")[-1] == "127.0.0.5"


def test_the_api_never_writes_to_the_data_file(api_file):
    before = api_file.read_bytes()
    client = TestClient(create_app(api_file))
    client.post("/check", json={"denomination": 750, "bonds": ["100001", "999999"]})
    client.post("/check/my-bonds")
    client.get("/draws")
    assert api_file.read_bytes() == before


# ------------------------------------------------------------------ build check
def test_the_smoke_test_used_after_packaging_passes(tmp_path):
    """Run in its own process: it creates its own QApplication, as the packaged .exe does."""
    pytest.importorskip("PyQt6")
    import os
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", config.DATA_DIR_ENV: str(tmp_path)}
    done = subprocess.run([sys.executable, str(root / "main.py"), "--smoke-test"], cwd=tmp_path,
                          env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert "smoke test ok: 8 pages opened" in done.stdout
    assert list(tmp_path.iterdir()) == []                 # nothing left behind


def test_version_flag(capsys):
    import main
    from app import __version__
    assert main.main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == __version__
