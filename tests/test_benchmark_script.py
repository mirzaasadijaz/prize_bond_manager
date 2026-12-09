"""The benchmark script runs end to end (tiny sizes, so it stays fast) and reports what it says."""
import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "benchmark_matching.py"


def test_benchmark_script_reports_every_measurement(tmp_path, capsys):
    spec = importlib.util.spec_from_file_location("benchmark_matching", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    out = tmp_path / "bench.json"
    assert module.main(["--sizes", "200", "--draws", "2", "--repeat", "2",
                        "--json", str(out)]) == 0
    table = capsys.readouterr().out
    assert "| 200 | 2 | 3,400 |" in table and "Environment: Python" in table
    data = json.loads(out.read_text(encoding="utf-8"))
    [result] = data["results"]
    assert result["winning_numbers"] == 3_400
    assert result["matches"] == result["agent_matches"]        # both paths find the same wins
    for key in ("index_build", "bulk_check", "agent_scan"):
        assert result[key]["iterations"] == 2 and result[key]["median_ms"] >= 0
