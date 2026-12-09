# Changelog

## 1.3.0 (unreleased)

### Fixed
- A binary file saved as `.csv` / `.tsv` / `.txt` (an Excel workbook or a picture renamed, a
  damaged download) gave a raw Python error in the import dialog; it is now refused with a clear
  message. CSV files with old Mac (CR) or mixed line endings used to fail with "new-line
  character seen in unquoted field"; they are read normally now. Damaged Excel and Word files say
  what may be wrong (damaged, password protected, an old `.doc` renamed).
- The packaged program kept its data next to the `.exe`, which fails in a folder ordinary users
  cannot write to (`C:\Program Files`). It now uses `%LOCALAPPDATA%\PrizeBondManager`, and keeps
  using the folder of the `.exe` when a `prize_bonds.db` (data of an earlier build) or a
  `portable.txt` is already there. Running from source is unchanged.
- An error that nobody caught ended the whole program without a word (PyQt6's default). It is now
  written to `logs/prize_bond_manager.log` in the data folder and shown in a message; failed
  background jobs are logged too.

### Added
- **Re-import warning:** when every copy a file would create already exists with exactly the same
  bonds, the import dialog says the file looks imported before and asks before importing it again
  (*Skip numbers I already have* needs no question).
- **Audit trail:** the History entries for approving, rejecting, restoring and undoing wins name
  the bonds and draws (`100056 (Rs 750, draw 2026-10-01)`, the first 25 and a count of the rest),
  and a match that could not be approved is logged with its reason.
- **Local API:** on this computer only, requests whose `Host` header names another server are
  refused (protection against DNS rebinding).
- `--version` and `--smoke-test` (opens every page on a temporary demo database; used to check
  the packaged program).
- `tools/benchmark_matching.py` and `docs/BENCHMARKS.md`: a reproducible benchmark of the bulk
  checker, the index build and the agent scan at 1,000 / 10,000 / 100,000 bonds.
- `tools/capture_screenshots.py` and `docs/screenshots/`: real application windows with
  fictional demo data.
- Packaging: `packaging/prize_bond_manager.spec` (PyInstaller, one folder, windowed),
  `packaging/build_windows.ps1`, and `docs/RELEASING.md` with draft release notes.
- GitHub Actions: `tests.yml` (Ubuntu with Python 3.10 / 3.12 / 3.13 and Windows with 3.12,
  read-only permissions, optional live-site job) and `build-windows.yml` (builds and smoke-tests
  the `.exe`, uploads it as an artifact, never publishes a release).
- Tests for all of the above, for network failures (no connection, timeouts, oversized downloads,
  retries), rollback of a failing import, and optional live tests (`pytest -m network`,
  `PBM_LIVE_TESTS=1`).
- `docs/SECURITY_AND_LICENSING.md`: data, network, API and dependency-licence review.

### Changed
- README rewritten as a project overview; the complete manual moved to `docs/USER_GUIDE.md`. The
  "10,000 bonds in about ten milliseconds" statement now points to the benchmark that measures it.
- The data file format is unchanged (schema 4); data files of every version open as before.

## 1.2.0

### Fixed
- **Undo approval** now does what the README and the tests describe: the match moves to the
  *Rejected* view of Pending Wins with the note "Win reverted", instead of going back into the
  review queue. It no longer brings back the "something to review" badge, "Approve all" cannot
  redo it by accident, and *Restore selected* brings it back when you want to review it again.
  The confirmation text and the activity log say the same. (This was the failing test
  `test_undoing_an_approval_removes_the_win_and_keeps_the_bond`.)
- **Back up database** froze the program for ever when the chosen file was the data file itself,
  or a file another program had locked. The data file is now refused at once with a message, a
  locked file is given up on after 15 seconds with a message, and no empty half-made backup is
  left behind.
- **Bulk edit of bonds** got quadratically slower as the selection grew (10,000 bonds took 5.6 s,
  20,000 took 25 s, with the window frozen). It is now linear: 0.1 s and 0.16 s.
- **Bulk edit of bonds** accepted any text as a date. Only real dates written like 2026-10-14 are
  accepted now.
- The **win-checking agent now looks again** after the edits that can create new matches: bulk
  edit of bonds, bulk price change of copies, and *Edit sale* (on the Sales page and inside Sale
  details), as a single *Edit bond* already did. The price dialog used to tell you to run a scan
  yourself.
- The local API's `since` filter handed a date object to SQLite, which relies on an adapter that
  Python 3.12 deprecates; it now passes ISO text.
- Help texts that were misleading: the bulk dialogs said to leave a date empty to clear it (dates
  are cleared with the *Unknown* tick); *Edit sale* only described one direction of a date change;
  *Export everything* named only some of the sheets it writes; saving a win report under an unknown
  extension named only two of the four formats; "match one of one of your bonds".
- `README.md` listed schema v3 and a copy that "never holds the same number twice" (it is: at one
  price); both corrected.

### Added
- **Edit draw...** on Draw Results (or double-click a recorded draw): correct a draw's date,
  price, name or location without retyping its winning numbers. Waiting matches that no longer
  apply are removed and the agent looks again; approved wins keep their approval and follow the
  corrected date, name and location (unless you changed a win's location yourself). Refused when
  two draws would share a date and a price, or when the new price would contradict approved wins.
- **File -> Restore from backup...**: the counterpart of *Back up database*. The file is checked
  first (a data file of this program, not from a newer version, not damaged), the dialog shows
  what the backup holds next to what the program holds now, and a copy of the current data is
  kept as `<name>.before-restore-<time>.bak` so the restore can be undone. An older backup is
  upgraded. PIN protected.
- `pytest.ini` (including a guard that turns the deprecated sqlite date adapter into an error),
  `app/ui/__init__.py`, and the `sample_data/` folder the README quick start uses.
- Tests for everything above, and for code that had none: bulk edit (database and dialogs),
  backup and restore, export, the Win List page (including Undo approval end to end), the Copies
  page, and the Win report window (HTML / text / Excel / CSV, copy to clipboard).

### Changed
- The "eligible bond" rules of the scan now live in one place (`BOND_TAKES_PART` in
  `wins_repo.py`) and are shared with *Edit draw*, so the two can never disagree.
