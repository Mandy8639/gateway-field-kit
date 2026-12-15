"""The frozen eval: integrity of the case file, and exact reproduction
of the committed results. If the system or the dataset changes, this
test fails until the eval is re-run and the new results are committed
on purpose."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))

import run_eval  # noqa: E402


def test_cases_file_matches_golden_hash():
    golden = (ROOT / "eval" / "GOLDEN.txt").read_text().strip()
    assert run_eval.cases_hash() == golden


def test_eval_reproduces_committed_results():
    committed = json.loads((ROOT / "eval" / "results.json").read_text())
    fresh = run_eval.run_eval()
    assert fresh == committed
    assert fresh["passed"] == fresh["total"]
    assert fresh["over_budget_completions"] == 0
    assert fresh["cross_customer_leaks"] == 0
    assert fresh["fabricated_completions"] == 0
