"""SQLite connection, schema, transactions, settings and the activity log."""
from __future__ import annotations

import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Iterator, Sequence

from .lock import FileLock

SCHEMA_VERSION = 4

KEEP = object()        # "leave this field as it is" for the update_* methods

SCHEMA = """
-- A copy is one physical book/batch of bonds.  Bonds inside it keep a stable
-- 1-based "position", so a win can say exactly where in the copy it sits.
CREATE TABLE IF NOT EXISTS copies (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL COLLATE NOCASE UNIQUE,
    first_number  TEXT,                       -- number at position 1 (kept even if that bond is later removed)
    size          INTEGER NOT NULL DEFAULT 0, -- number of positions in the copy
    note          TEXT,
    location      TEXT,                       -- optional: where the copy is kept / was bought
    created_at    TEXT NOT NULL,
    highlight     TEXT                        -- optional row colour chosen by the user, e.g. #FDE68A
);

-- A sale: one or more bonds sold to somebody.  The bonds stay in their copy (with their
-- position) but are marked as sold, so every list shows what you still hold.
CREATE TABLE IF NOT EXISTS sales (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_date     TEXT NOT NULL,
    buyer         TEXT,
    contact       TEXT,
    location      TEXT,                       -- optional: where the sale took place
    total_amount  INTEGER NOT NULL DEFAULT 0, -- what you received, in Rs
    note          TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT
);

-- The same number may be held in several copies (every one of those bonds wins
-- when the number is drawn), but one copy never holds a number twice.
CREATE TABLE IF NOT EXISTS bonds (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    number        TEXT NOT NULL,              -- display text, zero padded
    num           INTEGER NOT NULL,           -- numeric key used for matching
    denomination  INTEGER NOT NULL CHECK (denomination > 0),
    purchase_date TEXT,                       -- ISO yyyy-mm-dd or NULL
    status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'won')),
    copy_id       INTEGER REFERENCES copies(id) ON DELETE SET NULL,
    position      INTEGER CHECK (position IS NULL OR position > 0),
    created_at    TEXT NOT NULL,
    location      TEXT,                       -- optional: where this bond is kept
    sale_id       INTEGER REFERENCES sales(id) ON DELETE SET NULL,  -- set once it is sold
    sold_date     TEXT,                       -- copy of the sale date (draws before it are yours)
    last_prize_date TEXT,                     -- optional: date the last prize of this bond was taken
    highlight     TEXT                        -- optional row colour chosen by the user, e.g. #FDE68A
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_bonds_copy_position
    ON bonds(copy_id, position) WHERE copy_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_bonds_copy_num
    ON bonds(copy_id, denomination, num) WHERE copy_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_bonds_num ON bonds(num, denomination);
CREATE INDEX IF NOT EXISTS ix_bonds_status ON bonds(status, denomination);
CREATE INDEX IF NOT EXISTS ix_bonds_sale ON bonds(sale_id);

-- What was sold, as a snapshot (the sale survives later edits or deletion of the bond / copy).
CREATE TABLE IF NOT EXISTS sale_items (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id            INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    bond_id            INTEGER REFERENCES bonds(id) ON DELETE SET NULL,
    bond_number        TEXT NOT NULL,
    num                INTEGER NOT NULL,
    denomination       INTEGER NOT NULL,
    price              INTEGER NOT NULL DEFAULT 0,  -- what this bond was sold for, in Rs
    copy_id            INTEGER REFERENCES copies(id) ON DELETE SET NULL,
    copy_name          TEXT,
    copy_first_number  TEXT,
    position           INTEGER,
    copy_size          INTEGER,
    bond_location      TEXT
);
CREATE INDEX IF NOT EXISTS ix_sale_items_sale ON sale_items(sale_id);
CREATE INDEX IF NOT EXISTS ix_sale_items_bond ON sale_items(bond_id);

CREATE TABLE IF NOT EXISTS draws (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    draw_date     TEXT NOT NULL,
    denomination  INTEGER,                    -- NULL = applies to every denomination
    label         TEXT,
    location      TEXT,                       -- where the draw was held, e.g. Lahore
    created_at    TEXT NOT NULL,
    source        TEXT,                       -- 'Manual', or the web site the result came from
    source_url    TEXT,
    draw_no       INTEGER                     -- the draw's own number, e.g. 107
);

CREATE TABLE IF NOT EXISTS winning_numbers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    draw_id       INTEGER NOT NULL REFERENCES draws(id) ON DELETE CASCADE,
    number        TEXT NOT NULL,
    num           INTEGER NOT NULL,
    prize_label   TEXT NOT NULL DEFAULT 'Winner',
    prize_amount  INTEGER,
    UNIQUE (draw_id, num)
);
CREATE INDEX IF NOT EXISTS ix_winning_num ON winning_numbers(num);

-- Temporary list filled by the win-checking agent; nothing here has left the
-- waiting list until the user approves it.
CREATE TABLE IF NOT EXISTS pending_wins (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    bond_id            INTEGER NOT NULL REFERENCES bonds(id) ON DELETE CASCADE,
    winning_number_id  INTEGER NOT NULL REFERENCES winning_numbers(id) ON DELETE CASCADE,
    draw_id            INTEGER NOT NULL REFERENCES draws(id) ON DELETE CASCADE,
    found_at           TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending', 'approved', 'rejected')),
    resolved_at        TEXT,
    note               TEXT,
    UNIQUE (bond_id, winning_number_id)
);
CREATE INDEX IF NOT EXISTS ix_pending_status ON pending_wins(status);

-- The final win list.  Copy details are stored as a snapshot so the report
-- survives later edits or deletion of the bond, copy or draw.  A bond stays in
-- play after it wins, so one bond can have several rows here (other draws,
-- other places, other dates).
CREATE TABLE IF NOT EXISTS wins (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    bond_id            INTEGER REFERENCES bonds(id) ON DELETE SET NULL,
    draw_id            INTEGER REFERENCES draws(id) ON DELETE SET NULL,
    bond_number        TEXT NOT NULL,
    num                INTEGER NOT NULL,          -- numeric key; bonds sharing it win together
    denomination       INTEGER NOT NULL,
    draw_date          TEXT NOT NULL,
    draw_label         TEXT,
    prize_label        TEXT,
    prize_amount       INTEGER,
    copy_id            INTEGER REFERENCES copies(id) ON DELETE SET NULL,
    copy_name          TEXT,
    copy_first_number  TEXT,
    position           INTEGER,
    copy_size          INTEGER,
    approved_at        TEXT NOT NULL,
    location           TEXT,                      -- starts as the draw's location; editable
    claim_status       TEXT NOT NULL DEFAULT 'Not claimed yet',
    feedback           TEXT,                      -- free note: what the bank said, reference no ...
    updated_at         TEXT,
    bond_location      TEXT,                      -- where the bond itself is kept (snapshot)
    UNIQUE (bond_id, draw_id)                     -- a bond can win again in another draw
);
CREATE INDEX IF NOT EXISTS ix_wins_date ON wins(draw_date);

CREATE TABLE IF NOT EXISTS activity_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    action   TEXT NOT NULL,
    details  TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT
);
"""


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_iso() -> str:
    return date.today().isoformat()


SQLITE_BUSY, SQLITE_LOCKED = 5, 6        # step results meaning "somebody else has the file"


def give_up_after(seconds: float):
    """A ``Connection.backup`` progress callback that stops waiting for a locked file.

    Python retries a locked file for ever, which froze the window when the backup file was
    in use by another program (or was the data file itself).
    """
    started = time.monotonic()

    def check(status: int, remaining: int, total: int) -> None:
        if status in (SQLITE_BUSY, SQLITE_LOCKED) and time.monotonic() - started > seconds:
            raise TimeoutError("A file needed for this is locked by another program (is it open "
                               "in a database viewer?). Close it there and try again.")
    return check


class BackupError(ValueError):
    """A file cannot be restored from; the message is safe to show to the user."""


_COUNTED = ("bonds", "copies", "draws", "wins", "sales")


def _count_rows(con: sqlite3.Connection) -> dict:
    """How many bonds, copies, draws, wins and sales a data file holds (0 if it has no such table)."""
    tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return {name: (con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
                   if name in tables else 0) for name in _COUNTED}


def chunks(items: Sequence, size: int = 500) -> Iterator[Sequence]:
    """Split a sequence so IN (...) queries stay below SQLite's variable limit."""
    for i in range(0, len(items), size):
        yield items[i:i + size]


class DatabaseCore:
    """Owns the connection.  Domain methods are added by the mixins."""

    def __init__(self, path: str | Path = ":memory:", lock: bool = False):
        """``lock=True`` keeps a second app window from opening the same file (raises
        ``DatabaseInUseError``); the app uses it, tests and in-memory databases do not need it."""
        self.path = str(path)
        self._lock: FileLock | None = None
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            if lock:
                self._lock = FileLock(self.path)
        try:
            # isolation_level=None -> autocommit; tx() issues BEGIN/COMMIT itself.
            self.conn = sqlite3.connect(self.path, isolation_level=None)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")
            self._depth = 0
            self._migrate()
        except BaseException:
            conn = getattr(self, "conn", None)
            if conn is not None:                 # Windows cannot delete a file that is still open
                conn.close()
            if self._lock:
                self._lock.release()
            raise
        
    # -- lifecycle -----------------------------------------------------
    def _migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError("This database was created by a newer version of the app.")
        if version == SCHEMA_VERSION:
            return
        if version < 1:
            self.conn.executescript(SCHEMA)
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            return
        self._backup_before_upgrade()
        with self.tx():                       # all or nothing
            if version < 2:
                self._upgrade_to_2()
            if version < 3:
                self._upgrade_to_3()
            if version < 4:
                self._upgrade_to_4()
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _backup_before_upgrade(self) -> None:
        """Keep a copy of a data file as it was before its first upgrade."""
        if self.path == ":memory:":
            return
        target = Path(self.path)
        target = target.with_name(f"{target.name}.before-upgrade.bak")
        if not target.exists():
            self.backup_to(target)

    def _upgrade_to_2(self) -> None:
        """Version 2: location / status / feedback on wins, location on draws, and bonds that
        stay in play after a win (a bond can win again, so none is marked 'won' any more)."""
        for sql in (
                "ALTER TABLE draws ADD COLUMN location TEXT",
                "ALTER TABLE wins ADD COLUMN location TEXT",
                "ALTER TABLE wins ADD COLUMN claim_status TEXT NOT NULL "
                "DEFAULT 'Not claimed yet'",
                "ALTER TABLE wins ADD COLUMN feedback TEXT",
                "ALTER TABLE wins ADD COLUMN updated_at TEXT"):
            self.conn.execute(sql)
        back = self.conn.execute(
            "UPDATE bonds SET status = 'active' WHERE status = 'won'").rowcount
        self.log("Data file upgraded",
                 "Wins now have location, status and feedback; bonds that already won take part "
                 f"in every later draw ({back} bond(s) put back in play)")

    def _upgrade_to_3(self) -> None:
        """Version 3: optional location on bonds and copies, sales, and where a draw's numbers
        came from (typed in by hand or fetched from a web site)."""
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS sales ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, sale_date TEXT NOT NULL, buyer TEXT, "
            "contact TEXT, location TEXT, total_amount INTEGER NOT NULL DEFAULT 0, note TEXT, "
            "created_at TEXT NOT NULL, updated_at TEXT)")
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS sale_items ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE, "
            "bond_id INTEGER REFERENCES bonds(id) ON DELETE SET NULL, "
            "bond_number TEXT NOT NULL, num INTEGER NOT NULL, denomination INTEGER NOT NULL, "
            "price INTEGER NOT NULL DEFAULT 0, "
            "copy_id INTEGER REFERENCES copies(id) ON DELETE SET NULL, copy_name TEXT, "
            "copy_first_number TEXT, position INTEGER, copy_size INTEGER, bond_location TEXT)")
        for sql in (
                "ALTER TABLE copies ADD COLUMN location TEXT",
                "ALTER TABLE bonds ADD COLUMN location TEXT",
                "ALTER TABLE bonds ADD COLUMN sale_id INTEGER REFERENCES sales(id) "
                "ON DELETE SET NULL",
                "ALTER TABLE bonds ADD COLUMN sold_date TEXT",
                "ALTER TABLE draws ADD COLUMN source TEXT",
                "ALTER TABLE draws ADD COLUMN source_url TEXT",
                "ALTER TABLE draws ADD COLUMN draw_no INTEGER",
                "ALTER TABLE wins ADD COLUMN bond_location TEXT",
                "CREATE INDEX IF NOT EXISTS ix_bonds_sale ON bonds(sale_id)",
                "CREATE INDEX IF NOT EXISTS ix_sale_items_sale ON sale_items(sale_id)",
                "CREATE INDEX IF NOT EXISTS ix_sale_items_bond ON sale_items(bond_id)"):
            self.conn.execute(sql)
        marked = self.conn.execute(
            "UPDATE draws SET source = 'Manual' WHERE source IS NULL").rowcount
        self.log("Data file upgraded",
                 "Bonds and copies can have a location, bonds can be sold (Sales page) and "
                 f"draws remember where their numbers came from ({marked} draw(s) marked 'Manual')")

    def _upgrade_to_4(self) -> None:
        """Version 4: the date a bond's last prize was taken, and a colour the user can give to
        any bond or copy."""
        for sql in (
                "ALTER TABLE bonds ADD COLUMN last_prize_date TEXT",
                "ALTER TABLE bonds ADD COLUMN highlight TEXT",
                "ALTER TABLE copies ADD COLUMN highlight TEXT"):
            self.conn.execute(sql)
        self.log("Data file upgraded",
                 "Bonds have a 'last prize taken' date, and bonds and copies can be highlighted")

    def close(self) -> None:
        self.conn.close()
        if self._lock:
            self._lock.release()
            self._lock = None

    # -- transactions --------------------------------------------------
    @contextmanager
    def tx(self):
        """Atomic block; nested blocks become savepoints."""
        if self._depth == 0:
            self.conn.execute("BEGIN")
            name = None
        else:
            name = f"sp{self._depth}"
            self.conn.execute(f"SAVEPOINT {name}")
        self._depth += 1
        try:
            yield self.conn
        except BaseException:
            self._depth -= 1
            if name is None:
                self.conn.execute("ROLLBACK")
            else:
                self.conn.execute(f"ROLLBACK TO {name}")
                self.conn.execute(f"RELEASE {name}")
            raise
        else:
            self._depth -= 1
            if name is None:
                self.conn.execute("COMMIT")
            else:
                self.conn.execute(f"RELEASE {name}")

    # -- helpers -------------------------------------------------------
    def query(self, sql: str, params: Iterable | dict = ()) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value) -> None:
        self.conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, str(value)))

    def log(self, action: str, details: str = "") -> None:
        self.conn.execute(
            "INSERT INTO activity_log (ts, action, details) VALUES (?, ?, ?)",
            (now_iso(), action, details))

    def list_activity(self, limit: int = 5000) -> list[dict]:
        return self.query(
            "SELECT id, ts, action, details FROM activity_log ORDER BY id DESC LIMIT ?", (limit,))

    def is_data_file(self, other: str | Path) -> bool:
        """True when ``other`` is the very file this database is stored in."""
        if self.path == ":memory:" or not Path(other).exists():
            return False
        try:
            return os.path.samefile(other, self.path)
        except OSError:
            return False

    def backup_to(self, dest: str | Path, timeout: float = 15.0) -> None:
        """Write a consistent copy of the whole database to ``dest``.

        The data file in use cannot be its own backup (that used to freeze the program), and a
        ``dest`` that another program has locked is given up on after ``timeout`` seconds.
        """
        dest = Path(dest)
        if self.is_data_file(dest):
            raise ValueError("That is the data file the program is using right now. Choose "
                             "another file name for the backup.")
        existed = dest.exists()
        target = sqlite3.connect(str(dest), timeout=1.0)
        try:
            self.conn.backup(target, progress=give_up_after(timeout))
        except BaseException:
            target.close()                       # Windows cannot delete a file that is open
            if not existed:
                dest.unlink(missing_ok=True)     # no empty half-made backup left behind
            raise
        target.close()

    def counts(self) -> dict:
        """What this data file holds: ``{"bonds": n, "copies": n, "draws": n, ...}``."""
        return _count_rows(self.conn)

    @staticmethod
    def inspect_backup(path: str | Path) -> dict:
        """Check a file *without changing it* before it may replace the data.

        Returns ``{"version", "bonds", "copies", "draws", "wins", "sales", "saved"}`` or raises
        ``BackupError`` saying why the file cannot be used (not a data file of this program,
        made by a newer version, or damaged).
        """
        path = Path(path)
        if not path.exists():
            raise BackupError("That file does not exist.")
        if not path.is_file():
            raise BackupError("That is a folder, not a backup file.")
        try:
            con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=1.0)
        except sqlite3.Error as exc:
            raise BackupError(f"That file cannot be opened ({exc}).") from exc
        try:
            try:
                version = con.execute("PRAGMA user_version").fetchone()[0]
                tables = {row[0] for row in con.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'")}
            except sqlite3.DatabaseError as exc:
                raise BackupError("That file is not a Prize Bond Manager data file (it is not "
                                  "a database at all).") from exc
            if version > SCHEMA_VERSION:
                raise BackupError("That backup was made by a newer version of the program. "
                                  "Update the program first.")
            if version < 1 or not {"bonds", "copies", "draws", "wins"} <= tables:
                raise BackupError("That file is a database, but not a Prize Bond Manager data "
                                  "file.")
            try:
                verdict = con.execute("PRAGMA integrity_check").fetchone()[0]
                found = _count_rows(con)
            except sqlite3.DatabaseError as exc:
                verdict = str(exc)
            if verdict != "ok":
                raise BackupError(f"That backup is damaged and cannot be used ({verdict}).")
            found["version"] = version
            found["saved"] = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            return found
        finally:
            con.close()

    def restore_from(self, source: str | Path, timeout: float = 15.0) -> dict:
        """Replace everything stored here with a backup made by ``backup_to``.

        The file is checked first (``inspect_backup``), then a copy of what is stored now is kept
        beside the data file (``<name>.before-restore-<time>.bak``) so the restore can itself be
        undone.  The contents are replaced in one step inside the open connection; an older backup
        is upgraded afterwards.  Nothing changes when anything goes wrong.  Returns what the
        backup holds plus ``safety_copy`` (the path of the kept copy, None for in-memory data).
        """
        source = Path(source)
        if self.is_data_file(source):
            raise BackupError("That is the data file the program is using right now.")
        found = self.inspect_backup(source)
        safety = None
        if self.path != ":memory:":
            data = Path(self.path)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            safety = data.with_name(f"{data.name}.before-restore-{stamp}.bak")
            number = 1
            while safety.exists():               # never overwrite a copy (it may be the source!)
                number += 1
                safety = data.with_name(f"{data.name}.before-restore-{stamp}-{number}.bak")
            self.backup_to(safety, timeout)
        reader = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True, timeout=1.0)
        try:
            reader.backup(self.conn, progress=give_up_after(timeout))
        except BaseException:
            if safety is not None:               # nothing was replaced, so no copy is needed
                safety.unlink(missing_ok=True)
            raise
        finally:
            reader.close()
        self._migrate()
        self.log("Backup restored",
                 f"from {source.name} ({found['bonds']:,} bonds, {found['copies']:,} copies, "
                 f"{found['draws']:,} draws, {found['wins']:,} wins)"
                 + (f"; the data as it was is kept in {safety.name}" if safety else ""))
        found["safety_copy"] = str(safety) if safety else None
        return found
