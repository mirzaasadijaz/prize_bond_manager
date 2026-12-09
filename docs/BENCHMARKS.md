# Matching performance

Earlier versions of the README said the checker answers *10,000 bonds in about ten milliseconds*.
`tools/benchmark_matching.py` measures this in a way anyone can repeat, on synthetic data only.

```bash
python tools/benchmark_matching.py                         # 1,000 / 10,000 / 100,000 bonds
python tools/benchmark_matching.py --sizes 10000 --repeat 21 --json result.json
```

## What is measured

| Measurement | Code | What the clock covers | What is prepared before the clock starts |
| --- | --- | --- | --- |
| **Bulk check** | `app.api.checker.check_bonds` | Reading each bond number (text to display form and integer key), one dictionary lookup per bond, the price rule, collecting the hits | The list of bond numbers; the winning-number index |
| **Index build** | `WinningIndex.from_connection` | Loading every winning number of every draw from SQLite into the lookup dictionary | The data file. The local API builds the index once and reuses it until the data file changes |
| **Agent scan** | `Database.scan_for_matches` | The SQL join of every bond with every winning number, using the eligibility rules (price, sale date, purchase date, last prize date), **plus** writing every match to the Pending Wins table in one transaction | The data file. Pending Wins is emptied, untimed, before every repetition, so each run does a full first scan |

The bulk check is what *Agent -> Check a list of numbers* and `POST /check` do, without the HTTP
and JSON layer. The agent scan is what runs after you import bonds or save a draw.

**Synthetic data.** N distinct random 6-digit numbers for Rs 750 bonds, and 24 Rs 750 draws (about
two years of draws) of 1,700 winning numbers each (1 first, 3 second and 1,696 third prizes), so
40,800 winning numbers in total. The random seed is fixed, so every run uses the same numbers.
The data files are temporary and deleted afterwards. Each measurement runs once to warm up and is
then timed 11 times. The table gives the median, with the fastest and slowest run.

## Results

These were measured on 9 December 2026 in a cloud Linux container (a shared virtual machine, so
other workloads can add noise). Python 3.13.18 (CPython), SQLite 3.53.1,
Linux 6.18 x86-64, Intel Xeon @ 2.30 GHz, 4 logical CPUs.

| Bonds | Winning numbers | Matches found | Bulk check, median (min-max) | Index build, median | Agent scan, median (min-max) | Timed runs |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 40,800 | 51 | 1.09 ms (1.02-1.66) | 105.95 ms | 9.99 ms (9.14-11.28) | 11 |
| 10,000 | 40,800 | 473 | **7.67 ms** (7.39-7.82) | 88.67 ms | 15.05 ms (14.38-17.14) | 11 |
| 100,000 | 40,800 | 4,522 | 72.88 ms (68.70-81.80) | 93.77 ms | 59.42 ms (55.39-72.91) | 11 |

Building each synthetic data file took 0.2 s to 0.8 s and is not part of any timing.

**Conclusion.** The claim holds on this machine: checking 10,000 bonds against 40,800 winning
numbers took 7.7 ms (median). The bulk check grows linearly with the number of bonds, about
0.7 µs per bond. Building the index takes about 90 to 100 ms. That happens once per data file in
the API and the *Check a list of numbers* window, not once per check. The agent scan is done by
SQLite and stays under 60 ms even for 100,000 bonds, including writing about 4,500 pending rows.
At 1,000 bonds the index build median (106 ms) came out above the larger sizes, even though every
size loads the same 40,800 numbers. That is noise from the shared machine, not a trend.

## Limitations

- These numbers come from one cloud Linux machine. A typical Windows desktop will differ, and has
  not been measured. Run the script on the target machine to get its numbers.
- Synthetic bonds are random and spread evenly. Real holdings are mostly long consecutive ranges.
  That does not change the cost of a dictionary lookup or of an indexed join, but the number of
  matches can differ.
- The HTTP layer (`POST /check` with JSON parsing and Pydantic validation) is not part of the
  bulk-check figure. `tests/test_api.py` sends 10,000 bonds through FastAPI's test client and
  prints the time, but that is an in-process client, not a real network connection.
- Only one price is used. Draws for *any denomination* use a second lookup per bond, which adds a
  small constant cost.
