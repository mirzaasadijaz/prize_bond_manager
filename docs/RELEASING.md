# Building and releasing the Windows program

The release is a zip file holding a one-folder PyInstaller build:
`PrizeBondManager-<version>-windows-x64.zip` → `PrizeBondManager\PrizeBondManager.exe`, its
`_internal\` folder, `sample_data\` (fictional example files), `README.md` and `CHANGELOG.md`.
A `.sha256` file next to the zip holds its checksum.

**Status:** the PyInstaller spec has been built and smoke tested on **Linux** only. The Windows
build has **not yet been run or tested on Windows**. The first run of the *Build Windows program*
workflow, or of the script below on a Windows PC, is that first test.

## What the bundle contains, and what it does not

- The program, Python, PyQt6 (Qt widgets, the Windows platform plugin, styles), pandas, openpyxl,
  python-docx, pypdf and python-dateutil.
- **No data:** no `.db` file, no backups, no logs, no test files and no credentials. The packaged
  program creates its data file at `%LOCALAPPDATA%\PrizeBondManager\prize_bonds.db` the first time
  it starts. It keeps the data next to the `.exe` only when a `prize_bonds.db` or an empty
  `portable.txt` file is already there.
- **No local API:** fastapi and uvicorn are left out, so `--serve` is only available when the
  program runs from source (`pip install -r requirements-api.txt`).
- No UPX compression (UPX-packed files are often flagged by antivirus programs) and no code
  signing. Windows SmartScreen will warn about an unsigned download ("More info" → "Run anyway")
  until the program is signed with a code-signing certificate.

## Option A: build on GitHub (recommended)

1. Push the release commit, then open **Actions → Build Windows program → Run workflow**. Pushing
   a tag such as `v1.3.0` also starts it.
2. The workflow runs the test suite on Windows, builds with `packaging/build_windows.ps1`, starts
   the `.exe` with `--smoke-test` and stops if it fails.
3. Download the artifact **PrizeBondManager-windows-x64** (zip + `.sha256`) from the run's page.
   The workflow only has read access to the repository and **does not create a release**.

## Option B: build on a Windows PC

Requirements: Windows 10 or 11 (x64), 64-bit Python 3.10 to 3.13 on `PATH`, and an internet
connection for `pip`.

```powershell
git clone https://github.com/mirzaasadijaz/prize_bond_manager
cd prize_bond_manager
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

The script makes its own virtual environment (`.venv-build`), installs `requirements.txt` and
PyInstaller, writes the version information from `app/__init__.py`, builds, runs the smoke test
and writes the zip and checksum to `dist\`.

Manual equivalent (any platform, for checking the spec):

```bash
pip install -r requirements.txt -r packaging/requirements-build.txt
python packaging/make_version_info.py
pyinstaller --noconfirm --clean packaging/prize_bond_manager.spec
QT_QPA_PLATFORM=offscreen dist/PrizeBondManager/PrizeBondManager --smoke-test
```

## Checks before publishing

Run these on a real Windows PC, using a test data file rather than your real one
(for example `PrizeBondManager.exe --db C:\temp\try.db` or `--demo`):

- [ ] The zip unpacks and `PrizeBondManager.exe` starts without a console window.
- [ ] *Help → About* shows the new version.
- [ ] The data file is created under `%LOCALAPPDATA%\PrizeBondManager` (the sidebar shows its name;
      hover over it for the full path).
- [ ] Importing `sample_data\bonds_with_copies.csv`, `copies_workbook.xlsx` and
      `copies_list.docx` works, and so do the draw → Pending Wins → approve steps of the User Guide
      walkthrough.
- [ ] Backup, restore and export to Excel work.
- [ ] A second start on the same data file is refused with the "already open" message.
- [ ] An existing data file from an older version is upgraded, and `<name>.before-upgrade.bak` is
      written first.

## Publishing (the owner does this by hand)

1. Update `CHANGELOG.md` (move *Unreleased* under the version and date) and `app/__init__.py`.
2. Tag the commit: `git tag v1.3.0 && git push origin v1.3.0`.
3. Download the artifact from the workflow run and check the `.sha256`.
4. On GitHub: **Releases → Draft a new release**, choose the tag, paste the release notes
   (template: [release-notes-v1.3.0.md](release-notes-v1.3.0.md)), attach the zip and the
   `.sha256` file, then publish.

**Licence:** the repository has no licence yet. PyQt6 is available under the GPL v3 or a
commercial licence. Anyone who distributes the bundled `.exe`, which includes PyQt6, must follow
the GPL v3 terms (for example, the program's source has to be available under a GPL-compatible
licence) or hold a commercial PyQt licence. Settle this before publishing the zip. See
[SECURITY_AND_LICENSING.md](SECURITY_AND_LICENSING.md).
