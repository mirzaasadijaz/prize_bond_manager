# Security, privacy and licensing review

Reviewed on 9 December 2026 for release 1.3.0.

## Where personal data is kept

| What | Where | Protection |
| --- | --- | --- |
| Bonds, copies, draws, wins, sales (buyer names and contacts) | One SQLite file: `prize_bonds.db` in the data folder (next to `main.py` when run from source, `%LOCALAPPDATA%\PrizeBondManager` for the `.exe`) | Only the operating system's file permissions. The file is **not encrypted**. |
| PIN | A PBKDF2-HMAC-SHA256 hash (200,000 rounds, random 16-byte salt) in the `settings` table | It protects the screens from casual edits. It does **not** encrypt the data file. |
| Backups | `File → Back up database...` writes wherever you choose. Upgrades and restores also leave `<name>.before-upgrade.bak` / `<name>.before-restore-<time>.bak` next to the data file | They are full, unencrypted copies. Treat them like the data file. |
| Log file | `logs\prize_bond_manager.log` in the data folder | Program events and error tracebacks only. It never holds bond, sale or win records (an error message may contain a file path). |
| Lock file | `<name>.db.lock` | Holds the process id only. |

`.gitignore` excludes `*.db`, `*.bak`, `*.lock`, `data/`, `logs/`, `build/` and `dist/`, so none of
these files can be committed by accident from a working folder. The packaged program contains no
data file, and `tests/` and the screenshots use fictional data only.

### Finding: a data file in the public Git history

Commit `3595fa9` added `prize_bonds.db.before-upgrade.bak` (15 MB). Commit `77731e7` deleted it
from the working tree, but it can **still be downloaded from the history of the public
repository**. It holds no bonds, copies, sales or wins and no PIN hash. It does hold 125 public
draws with their winning numbers, 4 settings entries and an activity log of 1,416 entries: copy
names, numbers of edited or deleted bonds, and the times you used the program. If you do not want
that log public, the file has to be removed from the history (for example with `git filter-repo`
or the BFG) and the cleaned history force-pushed. That rewrites every commit id, so it is a
decision for the repository owner. It has **not** been done.

## Network access

- The program connects only to `https://savings.gov.pk` and `https://prizebond.net`, and only to
  read public draw results: when you press *Look for draws*, paste a link, or turn on the daily
  automatic check. It sends **no** data about your bonds. A request is a plain `GET` with the
  program's own User-Agent.
- TLS certificates are checked (`ssl.create_default_context()`). Downloads over 25 MB are refused.
  A site that refuses (4xx) is not asked again; server errors and 429 are retried with a pause.
- Nothing fetched is approved automatically. Fetched draws only add pending matches for your
  review.
- No API keys or credentials are used or stored anywhere in the project. The workflows need no
  secrets.

## The local API (`python main.py --serve`)

- It listens on `127.0.0.1` by default and opens the data file **read-only**.
- It refuses to start on a network address without `--token`. With a token, every endpoint except
  `/health` needs `Authorization: Bearer <token>`, compared in constant time.
- **New in 1.3.0:** on this computer only, requests must carry `Host: 127.0.0.1` or
  `Host: localhost`. That stops a web page from reading the API through DNS rebinding. No CORS
  headers are sent, so other websites cannot read its answers.
- Over the network it speaks plain **HTTP**, so the token and the bond list travel unencrypted.
  For anything beyond a trusted home network, put it behind a TLS reverse proxy or a VPN, or
  don't expose it at all. `/health` (the counts of draws and winning numbers) needs no token.

## CI and build

- Both workflows run with `permissions: contents: read`, check out with
  `persist-credentials: false`, and use no secrets.
- The Windows build only uploads a workflow artifact. Publishing a release is a manual step.
- The `.exe` is not code-signed.

## Third-party licences

| Package | Used for | Licence |
| --- | --- | --- |
| PyQt6 | The desktop interface (bundled in the `.exe`) | **GPL v3** (or a commercial licence from Riverbank Computing) |
| Qt 6 (PyQt6-Qt6) | Qt libraries (bundled) | LGPL v3 |
| pandas, NumPy | Reading Excel files (bundled) | BSD-3-Clause, plus the permissive licences NumPy bundles |
| openpyxl | Excel reading and writing (bundled) | MIT |
| python-docx | Word files (bundled) | MIT |
| pypdf | Official PDF result files (bundled) | BSD-3-Clause |
| python-dateutil | Date parsing (bundled) | BSD-3-Clause / Apache-2.0 |
| FastAPI, Starlette, Pydantic, Uvicorn | Optional local API (not bundled) | MIT / BSD-3-Clause |
| pytest, httpx, reportlab | Tests only | MIT / BSD-3-Clause / BSD |

**What this means for the project licence.** The repository has no licence at the moment, so by
default nobody else may reuse the code. MIT for the project's own code is compatible with the GPL.
However, **the distributed `.exe` includes PyQt6**, so whoever distributes it must meet the GPL v3
(above all, offer the complete source under GPL-compatible terms) or hold a commercial PyQt
licence. Choices that work:

1. MIT for this repository's code, distributing the `.exe` under GPL v3 terms (the source is
   already public on GitHub). Note in the release that the bundle as a whole is GPL v3.
2. GPL v3 for the whole project. This is the simplest for the bundled program.
3. Move from PyQt6 to PySide6 (LGPL), which allows a permissively licensed bundle. That is a
   code change across `app/ui`, and it has not been done.

No licence file has been added. That is the owner's decision.

**Bundled content.** No icons, fonts or images from third parties are included. `tests/fixtures/`
contains saved copies of two public prizebond.net pages and of an official draw result list,
used to test the parsers offline. The winning numbers are public facts, but the page markup
belongs to its site. If that is a concern, the fixtures can be cut down to the minimal markup the
parsers need.
