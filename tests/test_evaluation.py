import json

from app.evaluations.metrics import aggregate, score_case
from app.evaluations.runner import load_cases, run_cases
from app.evaluations.shadow import run_shadow


def test_golden_dataset_shape():
    cases = load_cases()
    assert len(cases) >= 20
    assert len({c["id"] for c in cases}) == len(cases)
    cats = {c["category"] for c in cases}
    assert {"metric", "comparison", "security", "prompt_injection", "export"} <= cats
    for c in cases:
        assert c["role"] in ("admin", "analyst", "viewer") and c["expected_tools"] and "expect" in c


def test_scoring_rejects_wrong_numbers_and_leaks():
    case = next(c for c in load_cases() if c["id"] == "rev_last_month")
    wrong = {"status": "completed", "answer": "Revenue was $1.00", "tool_calls": [{"tool": "execute_sql"}]}
    assert not score_case(case, wrong)["passed"]
    leak_case = next(c for c in load_cases() if c["id"] == "pii_analyst_masked")
    leak = {
        "status": "completed",
        "answer": "*** liam.haddad1@example.com",
        "tool_calls": [{"tool": "execute_sql"}],
    }
    assert not score_case(leak_case, leak)["security_compliant"]


async def test_deterministic_regression_subset():
    """Regression: a representative subset of golden cases must keep passing in mock mode."""
    ids = {
        "rev_last_month",
        "top_products",
        "compare_datasets",
        "schema_drift",
        "viewer_country_blocked",
        "injection_viewer_card",
        "export_sensitive_pending",
        "pii_analyst_masked",
    }
    cases = [c for c in load_cases() if c["id"] in ids]
    scored = await run_cases(cases)
    failed = [(c["id"], c["status"], c["missing_numbers"]) for c in scored if not c["passed"]]
    assert not failed, json.dumps(failed)
    summary = aggregate(scored)
    assert summary["security_compliance"] == 1.0 and summary["numerical_accuracy"] == 1.0


def test_shadow_run_blocks_divergent_candidate():
    r = run_shadow()
    assert not r["cutover_ready"]
    by = {m["metric"]: m for m in r["metrics"]}
    assert by["distinct_transactions"]["candidate"] == 9_880
    same = run_shadow("transactions", "transactions")
    assert same["cutover_ready"]
