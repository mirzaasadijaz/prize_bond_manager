"""Reproducible benchmark of bond matching, on synthetic (fictional) data only.

    python tools/benchmark_matching.py                     # 1,000 / 10,000 / 100,000 bonds
    python tools/benchmark_matching.py --sizes 10000 --repeat 21 --json result.json

Three things are timed separately, each with the input prepared *before* the clock starts:

1. **index build** - load the winning numbers of every draw from SQLite into the in-memory
   dictionary used by the bulk checker (``WinningIndex.from_connection``).  Done once per data
   file and cached by the local API, so it is not part of a check.
2. **bulk check** - ``check_bonds``: read each bond number (string -> display text + integer key),
   look it up, apply the price rule.  This is the "Check a list of numbers" window and the body
   of ``POST /check`` (without HTTP and JSON).  The bond list is built beforehand.
3. **agent scan** - ``Database.scan_for_matches``: the SQL join the win-checking agent runs over
   every bond and every winning number, *including* writing the new matches to the Pending Wins
   table inside a transaction.  The pending list is emptied (untimed) before every repetition,
   so each run does the full first-scan work.

Synthetic data: N distinct random 6-digit bond numbers of one price (Rs 750), and D draws of that
price with the shape of a Rs 750 draw (1 first prize, 3 second prizes, 1,696 third prizes =
1,700 winning numbers each).  A fixed seed makes every run use the same numbers.  The databases
are temporary files in a temporary folder and are deleted afterwards.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import platform
import random
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.api.checker import WinningIndex, check_bonds  # noqa: E402
from app.db import Database  # noqa: E402

PRICE = 750
TIERS = [("1st Prize", 1_500_000, 1), ("2nd Prize", 500_000, 3), ("3rd Prize", 9_300, 1_696)]


def cpu_name() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def environment() -> dict:
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "sqlite": sqlite3.sqlite_version,
        "os": platform.platform(),
        "cpu": cpu_name(),
        "logical_cpus": os.cpu_count(),
    }


def build_database(path: Path, bonds: int, draws: int, rng: random.Random) -> list[str]:
    """A data file with ``bonds`` loose bonds and ``draws`` draws; returns the bond numbers."""
    db = Database(path)
    numbers = rng.sample(range(100_000, 1_000_000), bonds)
    db.add_loose_bonds([(f"{n:06d}", n) for n in numbers], PRICE, "2020-01-01")
    for d in range(draws):
        draw_id = db.add_draw(f"2025-{d // 4 + 1:02d}-{(d % 4) * 7 + 1:02d}", PRICE,
                              f"Synthetic draw {d + 1}")
        winners = rng.sample(range(100_000, 1_000_000), sum(t[2] for t in TIERS))
        rows, at = [], 0
        for label, amount, count in TIERS:
            rows += [(f"{n:06d}", n, label, amount) for n in winners[at:at + count]]
            at += count
        db.add_winning_numbers(draw_id, rows)
    db.close()
    return [f"{n:06d}" for n in numbers]


def timed(run, repeat: int, before=None) -> list[float]:
    """Milliseconds of ``run()`` for ``repeat`` repetitions after one untimed warm-up."""
    times = []
    for i in range(repeat + 1):
        if before:
            before()
        gc.collect()
        started = time.perf_counter()
        result = run()
        elapsed = (time.perf_counter() - started) * 1000
        if i:                                      # the first run only warms caches up
            times.append(elapsed)
    return times, result


def stats(times: list[float]) -> dict:
    return {"median_ms": round(statistics.median(times), 3), "min_ms": round(min(times), 3),
            "max_ms": round(max(times), 3), "iterations": len(times)}


def bench(size: int, draws: int, repeat: int, seed: int, folder: Path) -> dict:
    rng = random.Random(seed + size)
    path = folder / f"bench_{size}.db"
    started = time.perf_counter()
    bond_numbers = build_database(path, size, draws, rng)
    setup_s = time.perf_counter() - started

    conn = sqlite3.connect(path)
    index_times, index = timed(lambda: WinningIndex.from_connection(conn), repeat)
    bonds = [(n, None, None) for n in bond_numbers]           # prepared before timing
    check_times, summary = timed(lambda: check_bonds(index, bonds, PRICE), repeat)
    conn.close()

    db = Database(path)
    scan_times, scan = timed(lambda: db.scan_for_matches(),
                             repeat, before=lambda: db.conn.execute("DELETE FROM pending_wins"))
    db.close()
    path.unlink()
    return {
        "bonds": size, "draws": draws, "winning_numbers": index.count,
        "matches": len(summary.hits), "agent_matches": scan.total_matches,
        "setup_seconds_untimed": round(setup_s, 2),
        "index_build": stats(index_times), "bulk_check": stats(check_times),
        "agent_scan": stats(scan_times),
    }


def markdown(results: list[dict], env: dict) -> str:
    lines = [
        f"Environment: Python {env['python']} ({env['implementation']}), SQLite {env['sqlite']}, "
        f"{env['os']}, {env['cpu']} ({env['logical_cpus']} logical CPUs)", "",
        "| Bonds | Draws | Winning numbers | Matches | Bulk check median (min-max) | "
        "Index build median | Agent scan median (min-max) | Iterations |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in results:
        c, i, s = r["bulk_check"], r["index_build"], r["agent_scan"]
        lines.append(
            f"| {r['bonds']:,} | {r['draws']} | {r['winning_numbers']:,} | {r['matches']:,} | "
            f"{c['median_ms']:.2f} ms ({c['min_ms']:.2f}-{c['max_ms']:.2f}) | "
            f"{i['median_ms']:.2f} ms | "
            f"{s['median_ms']:.2f} ms ({s['min_ms']:.2f}-{s['max_ms']:.2f}) | {c['iterations']} |")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sizes", type=int, nargs="+", default=[1_000, 10_000, 100_000])
    parser.add_argument("--draws", type=int, default=24,
                        help="draws of 1,700 winning numbers each (default 24: about two years "
                             "of Rs 750 draws)")
    parser.add_argument("--repeat", type=int, default=11, help="timed repetitions (default 11)")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--json", help="also write the raw results to this file")
    args = parser.parse_args(argv)

    env = environment()
    results = []
    with tempfile.TemporaryDirectory(prefix="pbm-bench-") as folder:
        for size in args.sizes:
            print(f"benchmarking {size:,} bonds ...", file=sys.stderr, flush=True)
            results.append(bench(size, args.draws, args.repeat, args.seed, Path(folder)))
    print(markdown(results, env))
    if args.json:
        Path(args.json).write_text(json.dumps({"environment": env, "args": vars(args),
                                               "results": results}, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
