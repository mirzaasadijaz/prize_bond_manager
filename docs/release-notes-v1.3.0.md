# Prize Bond Manager 1.3.0 (draft release notes, not published)

**Downloads:** `PrizeBondManager-1.3.0-windows-x64.zip` (unzip it, then run
`PrizeBondManager\PrizeBondManager.exe`) and its `.sha256` checksum.

The program is not code-signed, so Windows SmartScreen may warn the first time it runs: choose
*More info → Run anyway*.

## Highlights

- **Your data lives in your user folder.** The packaged program keeps its data in
  `%LOCALAPPDATA%\PrizeBondManager`. It stays next to the `.exe` if a `prize_bonds.db` (from an
  earlier build) or a `portable.txt` file is already there. Run from source, nothing changes.
- **A warning before importing the same file twice.** If every copy in a file already exists with
  exactly the same bonds, the import dialog says so and asks before adding them all a second time.
- **The History page names the bonds.** Approvals, rejections, restores and undone approvals now
  list the bonds and draws they were about (for example `100056 (Rs 750, draw 2026-10-01)`), not
  just how many there were.
- **Safer error handling.** An unexpected error no longer closes the program without a word. It
  is shown in a message and written to `logs\prize_bond_manager.log` in the data folder.
- **Files that could not be read are explained.** A binary file saved as `.csv`, or a damaged
  Excel or Word file, gives a clear message. CSV files with old Mac or mixed line endings are now
  read correctly.
- **The local API is safer.** When it runs on this computer only, it refuses requests made for
  another host name, which closes the DNS-rebinding route to your bond list.

## Compatibility

- Data files from every earlier version open as before. This release does not change the data
  format (schema 4).
- Command line: new `--version` and `--smoke-test` options. Existing options are unchanged.

## Known limitations

- This is the first Windows build made by the automated build. See the checklist in
  `docs/RELEASING.md`.
- The local API (`--serve`) is not included in the `.exe`. Use it from source.
- Fetching results depends on third-party websites. If a site changes or blocks automated
  requests, fetching fails with an explanation, and results can still be typed in or imported.

Full list of changes: see `CHANGELOG.md`.
