"""Optional integration tests against the real result sites.

They need the internet and depend on third-party pages that can change or block automated
requests, so they never run in the normal test suite.  Run them on purpose with:

    PBM_LIVE_TESTS=1 python -m pytest -m network tests/test_live_sources.py

(In CI they run only in the separate, manually started "live sources" job.)  Nothing is written
to any data file: the draws are only read and parsed.
"""
import os

import pytest

from app.online.fetcher import ResultFetcher
from app.online.model import Trace

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(os.environ.get("PBM_LIVE_TESTS") != "1",
                       reason="live network test - set PBM_LIVE_TESTS=1 to run it"),
]


@pytest.mark.parametrize("mode", ["prizebond.net", "official"])
def test_a_source_lists_and_reads_a_recent_rs_750_draw(mode):
    fetcher = ResultFetcher(mode=mode)
    trace = Trace()
    listed = fetcher.list_draws([750], trace)
    assert listed, f"{mode}: no draws listed. What was tried:\n{trace.text()}"
    newest = listed[0]
    assert newest.draw_date and newest.denomination == 750
    draw = fetcher.fetch(newest, trace)
    first = [p for p in draw.prizes if "1st" in p.label.lower() or "first" in p.label.lower()]
    assert draw.draw_date and first and first[0].numbers, trace.text()
