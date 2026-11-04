# Changelog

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
