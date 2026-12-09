"""Shadow runs: compute the same business metrics on the current data path (`transactions`)
and the candidate path (`transactions_v2`) and report divergence. Used as a cutover gate:
the candidate must stay within tolerance before it can replace production."""

from __future__ import annotations

from typing import Any

from app.evaluations.metrics import GT_PRINCIPAL
from app.services.datasets import internal_query

TOLERANCE_PCT = 0.5

METRICS = {
    "total_revenue": "SELECT ROUND(SUM(amount), 2) FROM {t} WHERE status = 'completed'",
    "revenue_2026_11": "SELECT ROUND(SUM(amount), 2) FROM {t} WHERE status = 'completed' AND year = 2026 AND month = 11",
    "transaction_count": "SELECT COUNT(*) FROM {t}",
    "distinct_transactions": "SELECT COUNT(DISTINCT transaction_id) FROM {t}",
    "active_customers": "SELECT COUNT(DISTINCT customer_id) FROM {t} WHERE status = 'completed'",
    "refund_rate_pct": "SELECT ROUND(100.0 * COUNT(*) FILTER (WHERE status = 'refunded') / COUNT(*), 3) FROM {t}",
    "avg_amount": "SELECT ROUND(AVG(amount), 4) FROM {t} WHERE status = 'completed'",
}


def run_shadow(current: str = "transactions", candidate: str = "transactions_v2") -> dict[str, Any]:
    rows = []
    for name, sql in METRICS.items():
        a = internal_query(GT_PRINCIPAL, sql.format(t=current)).rows[0][0]
        b = internal_query(GT_PRINCIPAL, sql.format(t=candidate)).rows[0][0]
        a, b = float(a or 0), float(b or 0)
        diff_pct = round(100 * (b - a) / a, 4) if a else 0.0
        rows.append(
            {
                "metric": name,
                "current": a,
                "candidate": b,
                "diff": round(b - a, 4),
                "diff_pct": diff_pct,
                "within_tolerance": abs(diff_pct) <= TOLERANCE_PCT,
            }
        )
    passed = all(r["within_tolerance"] for r in rows)
    return {
        "current": current,
        "candidate": candidate,
        "tolerance_pct": TOLERANCE_PCT,
        "metrics": rows,
        "cutover_ready": passed,
        "recommendation": "Candidate within tolerance: proceed with staged cutover."
        if passed
        else "Candidate diverges from production: block cutover, fix the pipeline and re-run the shadow comparison.",
    }
