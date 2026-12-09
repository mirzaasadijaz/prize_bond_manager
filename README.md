# Prize Bond Manager — Desktop Data Management & Automation

[![Tests](https://github.com/mirzaasadijaz/prize_bond_manager/actions/workflows/tests.yml/badge.svg)](https://github.com/mirzaasadijaz/prize_bond_manager/actions/workflows/tests.yml)
[![Build Windows program](https://github.com/mirzaasadijaz/prize_bond_manager/actions/workflows/build-windows.yml/badge.svg)](https://github.com/mirzaasadijaz/prize_bond_manager/actions/workflows/build-windows.yml)
![Python 3.10–3.13](https://img.shields.io/badge/python-3.10%E2%80%933.13-blue)
![PyQt6 · SQLite · FastAPI](https://img.shields.io/badge/stack-PyQt6%20%C2%B7%20SQLite%20%C2%B7%20FastAPI-informational)

A Windows-first desktop application (Python, PyQt6, SQLite) that imports records from messy
files, retrieves official results from the web, reconciles thousands of records against them in
milliseconds, and records nothing until a person approves it.

## Overview

Prize Bond Manager keeps track of Pakistani prize bonds: which bonds you hold, in which physical
book ("copy") and at which position, which draws have taken place, and which of your bonds have
won. It is about 19,500 lines of Python in 110 files, with 480 automated tests. All data
stays in one local SQLite file.

## Business problem

People who hold many prize bonds keep them in books of 100 or more, often in several places, and
the numbers are scattered across spreadsheets, Word lists and handwritten notes. For every draw
the published winning lists (thousands of numbers per draw) have to be compared with every bond
held. Done by hand this is slow and error-prone. A missed win means unclaimed money. A false
"win" leads to a wasted trip to the bank. The work is also full of edge cases: a number held in
two books, a bond bought after the draw, a bond sold before it, a bond that wins twice.

## Key capabilities

- **Structured and unstructured imports:** CSV/TSV (any delimiter and encoding), Excel (every
  sheet), Word (paragraphs and tables) and free text. Column headers are recognised by synonyms.
  Ranges such as `100001-100100` work inside cells. A preview comes first and the import is
  all-or-nothing. Problems are reported row by row, and re-importing the same file is detected.
- **Automated result retrieval:** a fallback chain over the official National Savings site (JSON
  API → list page → `.txt` → `.pdf`) and prizebond.net. A second site can be used to cross-check,
  every attempt is logged, and a quiet daily background check is available.
- **Record reconciliation:** a win-checking agent matches every bond with every winning number
  under business rules (price, sale date, purchase date, last prize taken). The same number held
  in several copies wins in every copy.
- **Fast matching:** an in-memory index checks 10,000 bonds in **7.7 ms** (median, see
  [benchmarks](docs/BENCHMARKS.md)). A local `POST /check` API handles up to 100,000 bonds per
  request.
- **Human review and approval:** matches wait in *Pending Wins*. Approval re-checks every row, and
  each step (approve, reject, restore, undo) is recorded in an audit log that names the bonds.
- **Local database management:** a versioned SQLite schema (v4) upgrades older files
  automatically after a backup. Changes are transactional with savepoints. Backup and restore are
  verified and keep a safety copy. An OS-level file lock stops two windows from using one data
  file, and an optional PIN guards edits.
- **Reporting:** win reports (with copy, first bond number and position) as HTML, text, Excel or
  CSV, claim tracking (status, location, feedback), a dashboard, and an export of any table or of
  the whole workbook.

## Screenshots

These are the real application windows, rendered with fictional demo data by
`tools/capture_screenshots.py`. They were captured with Qt's offscreen renderer on Linux, using
the app's own Fusion style. On Windows the fonts and title bar look slightly different.

| Dashboard | File import with preview |
| --- | --- |
| ![Dashboard](docs/screenshots/1-dashboard.png) | ![Import preview](docs/screenshots/2-import-preview.png) |
| **Pending Wins (human approval)** | **Win report** |
| ![Pending wins](docs/screenshots/3-pending-wins.png) | ![Win report](docs/screenshots/4-win-report.png) |

More: [Win List](docs/screenshots/4b-win-list.png) · [My Bonds](docs/screenshots/5-my-bonds.png)

## Architecture

```
main.py                      entry point: window, --serve (API), --demo, --smoke-test
app/
  config.py                  constants; where data lives (source run vs packaged .exe)
  logsetup.py                log file + last-resort error handler
  db/                        DATA LAYER: SQLite only, no UI
    core.py                  schema v4, migrations, transactions/savepoints, backup/restore
    lock.py                  OS file lock (one window per data file)
    bonds_repo.py            bonds and copies, positions, bulk edits
    draws_repo.py            draws and winning numbers
    wins_repo.py             agent scan (SQL), pending list, approval workflow, audit log
    sales_repo.py            sales with snapshots
  processing/                LOGIC: no UI
    parsers.py               CSV / Excel / Word / text → raw tables
    importer.py              columns, copies, positions; plan → preview → commit
    numbers.py               bond-number parsing (single, ranges, steps, lists)
    agent.py                 the win-checking agent (queues, never approves)
    reports.py, exporter.py  reports and CSV/Excel output
  online/                    FETCHER: polite HTTP client, source chain, parsers, saving
  api/                       BULK CHECKER: in-memory index + read-only FastAPI server
  ui/                        PyQt6: main window, 8 pages, dialogs, background worker
tests/                       pytest: unit, database, parsing, API, headless GUI tests
tools/                       benchmark, screenshots, sample-data generator
packaging/                   PyInstaller spec and Windows build script
```

The layers depend in one direction only: UI → processing/online/api → db. The data layer and the
logic have no Qt imports, which is why the matching core can also be served as an HTTP API and
tested without a display. The interface runs slow web requests on a worker thread, and the SQLite
connection stays on the main thread.

## Data processing workflow

```
 files (.csv .xlsx .docx .txt)         official results (API / .txt / .pdf / web page)
            │                                          │
   parse → recognise columns              fetch with fallbacks → parse → cross-check
   → plan copies & positions                           │
   → preview → commit (one transaction)      save draw (topped up, never duplicated)
            │                                          │
            └──────────────► SQLite data file ◄────────┘
                                   │
                   win-checking agent (indexed SQL join + rules)
                                   │
                            PENDING WINS  ── reject ──► Rejected (restorable)
                                   │ human approval (re-checked)
                                   ▼
                     WIN LIST (snapshot of copy/position) → reports, claim tracking
```

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest                       # GUI tests run headless (Qt "offscreen" platform)
```

- **480 tests** cover number parsing, every importer path (including damaged, binary and
  mis-encoded files), transactions and rollback, migrations from every older schema, backup and
  restore, the agent rules, the approval workflow and its audit trail, sales, the online parsers
  (on saved real pages, with the network mocked), the API (including authentication and the
  Host check), and headless GUI tests for every page and the dialogs that change data.
- The normal suite needs no internet and no private data, and skips nothing. Two optional live
  tests against the real sites run only with `PBM_LIVE_TESTS=1` (`pytest -m network`).
- CI ([`tests.yml`](.github/workflows/tests.yml)) runs the suite on Ubuntu with Python 3.10, 3.12
  and 3.13, and on Windows with 3.12. The live tests are a separate job you start by hand.
- Latest local run (9 December 2026, Linux, Python 3.13.18, headless Qt): **480 passed, 2
  skipped** (the two opt-in live tests), 91% line coverage of `app/`. The suite also passed
  on Python 3.10 (run before the last few tests were added). Windows has not been run locally;
  CI covers it.

## Performance benchmarks

`python tools/benchmark_matching.py` runs on synthetic data: 24 draws with 40,800 winning
numbers in total, 11 timed runs each, median shown.

| Bonds | Bulk check | Agent scan (SQL + writing matches) |
| ---: | ---: | ---: |
| 1,000 | 1.09 ms | 9.99 ms |
| 10,000 | 7.67 ms | 15.05 ms |
| 100,000 | 72.88 ms | 59.42 ms |

Measured on one cloud Linux VM (Xeon 2.3 GHz, Python 3.13). The winning-number index is built
once and takes about 90 ms. [docs/BENCHMARKS.md](docs/BENCHMARKS.md) explains exactly what is
timed, and its limitations.

## Installation

**Windows program:** download `PrizeBondManager-<version>-windows-x64.zip` from the
[Releases](https://github.com/mirzaasadijaz/prize_bond_manager/releases) page once a release is
published, unzip it and run `PrizeBondManager\PrizeBondManager.exe`. No Python is needed.

**From source** (Windows, macOS, Linux):

```bash
python -m venv .venv
.venv\Scripts\activate                 # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt        # + requirements-api.txt for the local API
python main.py --demo                  # try it with fictional demo data
python main.py                         # your own data (prize_bonds.db next to main.py)
```

## Windows executable instructions

- **Build on GitHub:** *Actions → Build Windows program → Run workflow*. It runs the tests on
  Windows, builds with PyInstaller, smoke-tests the `.exe` and uploads the zip as an artifact.
  It never publishes a release.
- **Build locally on Windows:**
  `powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1`
- The packaged program stores data in `%LOCALAPPDATA%\PrizeBondManager`. It keeps the data next to
  the `.exe` if `prize_bonds.db` or `portable.txt` is already there.

Requirements, what the bundle contains, the release checklist and the publishing steps:
[docs/RELEASING.md](docs/RELEASING.md). **Status:** the PyInstaller spec has been built and
smoke tested on Linux. The Windows `.exe` has not yet been built or tested on Windows.

## Development setup

```bash
pip install -r requirements-dev.txt
python -m pytest -q                              # full suite, about 1.5 minutes
python main.py --smoke-test                      # opens every page on a temporary demo DB
python tools/benchmark_matching.py               # performance
python tools/capture_screenshots.py              # regenerate docs/screenshots
python tools/make_sample_data.py                 # regenerate sample_data/
```

On headless Linux, install Qt's system libraries first
(`libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3`) and set `QT_QPA_PLATFORM=offscreen`.

## Configuration

| Setting | Effect |
| --- | --- |
| `--db FILE` / `PRIZE_BOND_DB` | Data file. A bare name goes in the data folder, a full path is used as given |
| `PRIZE_BOND_HOME` | Overrides the data folder |
| `portable.txt` next to the `.exe` | Keep data next to the program (portable use) |
| `--demo` | A fresh `demo.db` with fictional data |
| `--serve [--host H --port P --token T]` | Read-only local checking API; a token is required off `127.0.0.1` |
| `--reset-pin` | Remove a forgotten PIN |
| In the app | Agent auto-run, daily online check and source, PIN: all stored in the data file |

## Limitations

- Fetching results depends on third-party sites that can change or block automated requests. The
  official JSON API currently answers 401. The parsers are tested against saved pages. In this
  build environment the live sites could not be reached, so the live tests have not been run
  here.
- The data file and backups are not encrypted, and the PIN only guards the screens.
- The local API speaks plain HTTP. Use it locally or behind TLS.
- The Windows `.exe` is unsigned (SmartScreen warns) and does not include the API.
- The interface is in English only.
- Screenshots were rendered on Linux with Qt's offscreen platform, not captured on Windows.

The same engineering patterns (tolerant multi-format import, reconciliation of large record sets
against an external source, a human approval queue with an audit trail, and local transactional
storage) apply to problems such as **inventory reconciliation, invoice processing and business
record management**. Those are possible applications of the approach. This repository
implements only prize bond management.

## Documentation

- [User Guide](docs/USER_GUIDE.md): every screen, rule and file format in detail
- [Benchmarks](docs/BENCHMARKS.md) · [Releasing](docs/RELEASING.md) ·
  [Security & licensing review](docs/SECURITY_AND_LICENSING.md)

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## License

No license has been chosen yet, so all rights are reserved by the author. Note that PyQt6 is
GPL v3. See [docs/SECURITY_AND_LICENSING.md](docs/SECURITY_AND_LICENSING.md) before distributing
builds.

## Author

**Asad** · GitHub [@mirzaasadijaz](https://github.com/mirzaasadijaz)
