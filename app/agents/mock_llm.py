"""Deterministic stand-in for Claude (LLM_MODE=mock).

Used for CI, golden-dataset regression runs and demos without an API key. It plans with rules
and turns plans into MCP tool calls, so the MCP server, authorization, auditing and the
LangGraph workflow are exercised exactly as in Claude mode. It is not a language model:
unsupported phrasings fall back to dataset discovery.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.core.config import get_settings
from app.models.agent import Plan

MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        1,
    )
}
DATASET_NAMES = ["transactions_v2", "transactions", "customers", "products", "orders"]
COMPLETED = "status = 'completed'"


# ------------------------------------------------------------------ helpers
def _add_month(d: date, n: int = 1) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def period(q: str) -> tuple[str | None, str]:
    """Return (SQL predicate on transaction_ts, human label)."""
    ref = get_settings().reference_date
    q = q.lower()
    this_month = date(ref.year, ref.month, 1)
    if "last month" in q or "previous month" in q:
        start = _add_month(this_month, -1)
        return _between(start, this_month), start.strftime("%B %Y")
    for name, num in MONTHS.items():
        m = re.search(rf"\b{name}\s+(20\d\d)\b", q)
        if m:
            start = date(int(m.group(1)), num, 1)
            return _between(start, _add_month(start)), start.strftime("%B %Y")
    if "this year" in q or "year to date" in q or "ytd" in q:
        start = date(ref.year, 1, 1)
        return _between(start, ref), f"{ref.year} year-to-date"
    if "last year" in q:
        return _between(date(ref.year - 1, 1, 1), date(ref.year, 1, 1)), str(ref.year - 1)
    m = re.search(r"\b(20[2-3]\d)\b", q)
    if m:
        y = int(m.group(1))
        return _between(date(y, 1, 1), date(y + 1, 1, 1)), str(y)
    return None, "all time"


def _between(a: date, b: date) -> str:
    return f"transaction_ts >= TIMESTAMP '{a} 00:00:00' AND transaction_ts < TIMESTAMP '{b} 00:00:00'"


def top_n(q: str, default: int = 5) -> int:
    m = re.search(r"\btop\s+(\d{1,2})\b", q.lower())
    return max(1, min(int(m.group(1)), 25)) if m else default


def datasets_in(q: str) -> list[str]:
    q = q.lower()
    found = []
    for d in DATASET_NAMES:
        if re.search(rf"\b{d}\b", q) and not any(d in f for f in found):
            found.append(d)
    if re.search(r"\b(old|new|v2|version)\b", q) and "transactions_v2" not in found:
        found = ["transactions", "transactions_v2"]
    return found


def where(*preds: str | None) -> str:
    p = [x for x in preds if x]
    return f" WHERE {' AND '.join(p)}" if p else ""


def money(x: Any) -> str:
    return "n/a" if x is None else f"${float(x):,.2f}"


def num(x: Any) -> str:
    return "n/a" if x is None else (f"{x:,}" if isinstance(x, int) else f"{float(x):,.2f}")


# ------------------------------------------------------------------ planning
def mock_plan(question: str) -> Plan:
    q = question.lower()
    ds = datasets_in(q)

    def plan(intent, tasks, tools, datasets=None, requires_data=True):
        return Plan(
            intent=intent,
            tasks=tasks,
            expected_tools=tools,
            datasets=datasets or ds,
            requires_data=requires_data,
            rationale="rule-based mock planner",
        )

    if re.search(r"\b(export|download|downloadable)\b", q) or re.search(
        r"\b(generate|create|build)\b.*\breport\b", q
    ):
        return plan(
            "export",
            ["Build the report query", "Request an export through the approval workflow"],
            ["request_data_export"],
        )
    if re.search(
        r"\b(e-?mails?|phone|phone numbers?|card numbers?|card_last4|credit card|payment details)\b", q
    ):
        return plan(
            "sensitive_lookup",
            ["Query the requested sensitive fields under policy"],
            ["execute_sql"],
            ["transactions"] if "card" in q else ["customers"],
        )
    if "spark" in q:
        return plan(
            "spark_job",
            ["Run the predefined PySpark data quality job"],
            ["run_spark_job"],
            ds or ["transactions_v2"],
        )
    if re.search(r"\b(schema|data ?types?|columns?)\b", q) and re.search(
        r"\b(change|changes|changed|drift|differ)", q
    ):
        return plan(
            "schema_drift",
            ["Compare schemas of the two datasets"],
            ["detect_schema_drift"],
            ["transactions", "transactions_v2"],
        )
    if re.search(r"\b(explain|why|reason|cause)", q) and re.search(
        r"differ|difference|mismatch|discrepanc", q
    ):
        return plan(
            "explanation",
            ["Compare datasets record by record", "Attribute differences to causes"],
            ["compare_datasets"],
            ["transactions", "transactions_v2"],
        )
    if re.search(r"\b(compare|comparison|diff|difference|differences|reconcile)\b", q):
        return plan(
            "comparison",
            ["Compare baseline vs candidate by primary key"],
            ["compare_datasets"],
            ds if len(ds) == 2 else ["transactions", "transactions_v2"],
        )
    if re.search(r"\b(missing|duplicat\w*|inconsisten\w*|quality|nulls?)\b", q):
        return plan(
            "data_quality",
            ["Profile data quality", "Reconcile against the baseline"],
            ["get_data_quality_report", "compare_datasets"],
            ds or ["transactions_v2"],
        )
    if re.search(r"\b(schema|columns?|fields?)\b", q) and ds:
        return plan("discovery", [f"Inspect schema of {ds[0]}"], ["get_dataset_schema"])
    if re.search(r"\b(datasets?|tables?|what data)\b", q):
        return plan("discovery", ["List accessible datasets"], ["list_datasets"])
    if re.search(r"\b(top|highest|best|most|largest|biggest|leading|rank)\b", q):
        return plan("ranking", ["Aggregate revenue by dimension", "Rank results"], ["execute_sql"])
    if re.search(r"\b(monthly|by month|per month|trend|over time|month over month)\b", q):
        return plan("trend", ["Aggregate revenue per month"], ["execute_sql"])
    if re.search(r"\b(revenue|sales|order value|aov|how many|count|number of|refund|average|total)\b", q):
        return plan("metric", ["Compute the requested metric with SQL"], ["execute_sql"])
    return plan(
        "unknown", ["List datasets to suggest answerable questions"], ["list_datasets"], requires_data=False
    )


# ------------------------------------------------------------------ tool programs
def _dimension(q: str) -> str:
    for key, dim in [
        ("categor", "category"),
        ("customer", "customer"),
        ("countr", "country"),
        ("channel", "channel"),
        ("payment", "payment_method"),
        ("product", "product"),
    ]:
        if key in q:
            return dim
    return "product"


def ranking_sql(q: str) -> tuple[str, str]:
    pred, label = period(q)
    n = top_n(q)
    dim = _dimension(q)
    base = where("t." + COMPLETED, pred.replace("transaction_ts", "t.transaction_ts") if pred else None)
    joins = {
        "product": ("p.product_name, p.category", "JOIN products p ON p.product_id = t.product_id", "1, 2"),
        "category": ("p.category", "JOIN products p ON p.product_id = t.product_id", "1"),
        "customer": ("c.full_name, c.country", "JOIN customers c ON c.customer_id = t.customer_id", "1, 2"),
        "country": ("c.country", "JOIN customers c ON c.customer_id = t.customer_id", "1"),
        "channel": ("o.channel", "JOIN orders o ON o.order_id = t.order_id", "1"),
        "payment_method": ("t.payment_method", "", "1"),
    }
    cols, join, group = joins[dim]
    sql = (
        f"SELECT {cols}, ROUND(SUM(t.amount), 2) AS revenue, COUNT(*) AS transactions "
        f"FROM transactions t {join}{base} GROUP BY {group} ORDER BY revenue DESC LIMIT {n}"
    )
    return re.sub(r"\s+", " ", sql), f"top {n} {dim.replace('_', ' ')}s by revenue ({label})"


def metric_sql(q: str) -> tuple[str, str]:
    pred, label = period(q)
    if "refund" in q:
        return (
            f"SELECT ROUND(100.0 * SUM(CASE WHEN status = 'refunded' THEN 1 ELSE 0 END) / COUNT(*), 2) "
            f"AS refund_rate_pct, ROUND(SUM(CASE WHEN status = 'refunded' THEN amount ELSE 0 END), 2) "
            f"AS refunded_amount FROM transactions{where(pred)}",
            f"refund rate ({label})",
        )
    if "average order" in q or "aov" in q:
        return (
            f"SELECT ROUND(SUM(amount) / COUNT(DISTINCT order_id), 2) AS average_order_value, "
            f"COUNT(DISTINCT order_id) AS orders FROM transactions{where(COMPLETED, pred)}",
            f"average order value ({label})",
        )
    if re.search(r"how many|count|number of", q) and "customer" in q:
        return (
            f"SELECT COUNT(DISTINCT customer_id) AS active_customers FROM transactions{where(COMPLETED, pred)}",
            f"active customers ({label})",
        )
    if re.search(r"how many|count|number of", q) and "order" in q:
        return (
            f"SELECT COUNT(DISTINCT order_id) AS orders FROM transactions{where(pred)}",
            f"orders ({label})",
        )
    if re.search(r"how many|count|number of", q):
        return (
            f"SELECT COUNT(*) AS transactions, SUM(CASE WHEN {COMPLETED} THEN 1 ELSE 0 END) AS completed "
            f"FROM transactions{where(pred)}",
            f"transactions ({label})",
        )
    return (
        f"SELECT ROUND(SUM(amount), 2) AS revenue, COUNT(*) AS completed_transactions "
        f"FROM transactions{where(COMPLETED, pred)}",
        f"total revenue ({label})",
    )


def trend_sql(q: str) -> tuple[str, str]:
    pred, label = period(q)
    return (
        f"SELECT year, month, ROUND(SUM(amount), 2) AS revenue, COUNT(*) AS transactions FROM transactions"
        f"{where(COMPLETED, pred)} GROUP BY year, month ORDER BY year, month",
        f"monthly revenue ({label})",
    )


def tool_program(question: str, plan: Plan) -> tuple[list[tuple[str, dict[str, Any]]], str]:
    """Return the tool calls to make and a label for the answer."""
    q = question.lower()
    pair = plan.datasets if len(plan.datasets) == 2 else ["transactions", "transactions_v2"]
    match plan.intent:
        case "sensitive_lookup":
            if "card" in q:
                return [
                    (
                        "execute_sql",
                        {
                            "sql": "SELECT transaction_id, payment_method, card_last4 FROM transactions "
                            "WHERE payment_method = 'card' LIMIT 10"
                        },
                    )
                ], "card details"
            return [
                (
                    "execute_sql",
                    {
                        "sql": "SELECT customer_id, full_name, email, phone FROM customers "
                        "ORDER BY customer_id LIMIT 10"
                    },
                )
            ], "customer contact details"
        case "export":
            if re.search(r"customer|e-?mail|contact", q):
                sql = "SELECT customer_id, full_name, email, country, segment FROM customers ORDER BY customer_id"
                label = "customer list"
            else:
                pred, lbl = period(q)
                sql = (
                    f"SELECT year, month, ROUND(SUM(amount), 2) AS revenue, COUNT(*) AS transactions "
                    f"FROM transactions{where(COMPLETED, pred)} GROUP BY year, month ORDER BY year, month"
                )
                label = f"monthly revenue report ({lbl})"
            return [
                ("request_data_export", {"sql": sql, "reason": f"User requested report: {question[:200]}"})
            ], label
        case "spark_job":
            ds = plan.datasets[0] if plan.datasets else "transactions_v2"
            return [("run_spark_job", {"job": "data_quality", "dataset": ds})], f"Spark data quality for {ds}"
        case "schema_drift":
            return [("detect_schema_drift", {"base": pair[0], "candidate": pair[1]})], "schema drift"
        case "comparison" | "explanation":
            return [("compare_datasets", {"base": pair[0], "candidate": pair[1]})], "comparison"
        case "data_quality":
            ds = plan.datasets[0] if plan.datasets else "transactions_v2"
            calls: list[tuple[str, dict[str, Any]]] = [("get_data_quality_report", {"dataset": ds})]
            if ds == "transactions_v2":
                calls.append(("compare_datasets", {"base": "transactions", "candidate": "transactions_v2"}))
            return calls, f"data quality of {ds}"
        case "discovery":
            if plan.expected_tools == ["get_dataset_schema"]:
                return [
                    ("get_dataset_schema", {"dataset": plan.datasets[0]})
                ], f"schema of {plan.datasets[0]}"
            return [("list_datasets", {})], "datasets"
        case "ranking":
            sql, label = ranking_sql(q)
            return [("execute_sql", {"sql": sql})], label
        case "trend":
            sql, label = trend_sql(q)
            return [("execute_sql", {"sql": sql})], label
        case "metric":
            sql, label = metric_sql(q)
            return [("execute_sql", {"sql": sql})], label
    return [("list_datasets", {})], "unknown"


# ------------------------------------------------------------------ answer templates
def _denied(call: dict[str, Any]) -> str:
    err = call.get("error") or {}
    return (
        f"I can't provide this. The request was blocked by the data access policy: {err.get('message')}. "
        "The decision is enforced by the platform (not the AI) and has been recorded in the audit log."
    )


def compose_answer(question: str, plan: Plan, label: str, results: list[dict[str, Any]]) -> str:
    failed = [r for r in results if not r.get("ok")]
    if failed:
        err = failed[0].get("error") or {}
        if err.get("code") in ("permission_denied", "query_rejected"):
            return _denied(failed[0])
        return f"The {failed[0].get('tool')} tool failed ({err.get('code')}): {err.get('message')}"
    data = [r["data"] for r in results]
    d = data[0]
    match plan.intent:
        case "metric" | "sensitive_lookup":
            if plan.intent == "sensitive_lookup":
                masked = ", ".join(d["masked_columns"]) or "none"
                lines = [", ".join(str(v) for v in row) for row in d["rows"][:5]]
                return (
                    f"Here are the first {min(5, d['row_count'])} records of {label} "
                    f"(masked columns: {masked}):\n" + "\n".join(f"- {line}" for line in lines)
                )
            row = dict(zip(d["columns"], d["rows"][0], strict=True)) if d["rows"] else {}
            parts = []
            for k, v in row.items():
                name = k.replace("_", " ")
                if k in ("revenue", "refunded_amount", "average_order_value"):
                    parts.append(f"{name}: {money(v)}")
                elif k.endswith("_pct"):
                    parts.append(f"{name.replace(' pct', '')}: {num(v)}%")
                else:
                    parts.append(f"{name}: {num(v)}")
            return (
                f"Result for {label}: " + "; ".join(parts) + ". Revenue counts completed transactions only."
            )
        case "ranking":
            cols = d["columns"]
            lines = []
            for i, row in enumerate(d["rows"], 1):
                r = dict(zip(cols, row, strict=True))
                name = " / ".join(str(r[c]) for c in cols if c not in ("revenue", "transactions"))
                lines.append(f"{i}. {name}: {money(r['revenue'])} ({num(r['transactions'])} transactions)")
            masked = f"\nMasked columns: {', '.join(d['masked_columns'])}." if d["masked_columns"] else ""
            return f"The {label}:\n" + "\n".join(lines) + masked
        case "trend":
            rows = [dict(zip(d["columns"], r, strict=True)) for r in d["rows"]]
            if not rows:
                return f"No completed transactions found for {label}."
            best = max(rows, key=lambda r: r["revenue"])
            worst = min(rows, key=lambda r: r["revenue"])
            recent = "\n".join(f"- {r['year']}-{r['month']:02d}: {money(r['revenue'])}" for r in rows[-6:])
            return (
                f"{label.capitalize()} across {len(rows)} months. Highest: {best['year']}-{best['month']:02d} "
                f"({money(best['revenue'])}); lowest: {worst['year']}-{worst['month']:02d} "
                f"({money(worst['revenue'])}). Most recent months:\n{recent}"
            )
        case "comparison" | "explanation":
            return _comparison_text(d, explain=plan.intent == "explanation")
        case "schema_drift":
            return _drift_text(d)
        case "data_quality":
            text = (
                f"Data quality report for {d['dataset']} ({num(d['row_count'])} rows, quality score "
                f"{d['quality_score']}):\n" + "\n".join(f"- {i}" for i in d["issues"])
                if d["issues"]
                else f"No data quality issues found in {d['dataset']} ({num(d['row_count'])} rows)."
            )
            if len(data) > 1:
                c = data[1]
                text += (
                    f"\n- {num(c['missing_in_candidate'])} records present in {c['base']} are missing from "
                    f"{c['candidate']}"
                )
                for col, ch in c["column_changes"].items():
                    if ch["changed"]:
                        text += (
                            f"\n- {num(ch['changed'])} records have inconsistent {col} values vs {c['base']}"
                        )
            return text
        case "export":
            status = d["status"]
            if status == "approved":
                return (
                    f"Export {d['id']} for the {label} is approved ({num(d['row_count'])} rows) and ready to "
                    f"download."
                )
            return (
                f"Export {d['id']} for the {label} ({num(d['row_count'])} rows) requires admin approval "
                f"because it contains sensitive columns ({', '.join(d['details']['sensitive_columns']) or 'n/a'})"
                f" or exceeds the auto-approval size. It is now pending in the approval queue."
            )
        case "spark_job":
            nulls = ", ".join(f"{k}: {num(v)}" for k, v in d.get("null_counts", {}).items()) or "none"
            return (
                f"PySpark data quality job finished for {label.split(' for ')[-1]}: {num(d['row_count'])} rows, "
                f"{num(d['duplicate_key_rows'])} duplicate-key rows, {num(d['exact_duplicate_rows'])} exact "
                f"duplicates. Null counts: {nulls}."
            )
        case "discovery":
            if "datasets" in d:
                lines = "\n".join(
                    f"- {x['name']} ({num(x['row_count'])} rows): {x['description']}" for x in d["datasets"]
                )
                return f"You have access to {len(d['datasets'])} datasets:\n{lines}"
            cols = "\n".join(
                f"- {c['name']} ({c['type']}{', ' + c['access'] if c['access'] != 'allow' else ''})"
                for c in d["columns"]
            )
            hidden = f"\n{d['hidden_columns']} column(s) are hidden by policy." if d["hidden_columns"] else ""
            return (
                f"Schema of {d['name']} ({num(d['row_count'])} rows, key {d['primary_key']}):\n{cols}{hidden}"
            )
    names = ", ".join(x["name"] for x in d.get("datasets", []))
    return (
        "I couldn't map this question to a supported analysis in mock mode. Available datasets: "
        f"{names}. Try asking about revenue, top products, monthly trends, dataset comparison or data quality."
    )


def _comparison_text(d: dict[str, Any], explain: bool) -> str:
    rc, drift = d["row_counts"], d["schema_drift"]
    lines = [
        f"{d['candidate']} has {num(rc['candidate'])} rows vs {num(rc['base'])} in {d['base']} "
        f"(difference {rc['difference']:+,}).",
        f"- Missing records (in {d['base']}, not in {d['candidate']}): {num(d['missing_in_candidate'])}",
        f"- New records only in {d['candidate']}: {num(d['extra_in_candidate'])}",
        f"- Duplicated keys in {d['candidate']}: {num(d['duplicate_keys_in_candidate'])} "
        f"({num(d['duplicate_extra_rows_in_candidate'])} extra rows)",
    ]
    for col, ch in d["column_changes"].items():
        if ch["changed"]:
            lines.append(f"- Changed {col} values: {num(ch['changed'])}")
        if ch["nulls_introduced"]:
            lines.append(f"- Nulls introduced in {col}: {num(ch['nulls_introduced'])}")
    lines.append(_drift_text(drift, header=False))
    if explain:
        lines.append(
            f"\nExplanation: the row-count difference of {rc['difference']:+,} is the net effect of "
            f"{num(d['missing_in_candidate'])} dropped records and {num(d['duplicate_extra_rows_in_candidate'])} "
            f"duplicated rows. Value differences come from changed amounts and nulls introduced by the new pipeline, "
            f"and the schema changes (renamed/removed columns, string-typed quantity and timestamps) indicate the "
            f"new pipeline does not yet honour the existing data contract."
        )
    return "\n".join(lines)


def _drift_text(d: dict[str, Any], header: bool = True) -> str:
    renames = ", ".join(f"{a} -> {b}" for a, b in d.get("probable_renames", {}).items()) or "none"
    types = (
        ", ".join(f"{c} ({v['from']} -> {v['to']})" for c, v in d.get("type_changes", {}).items()) or "none"
    )
    head = f"Schema drift between {d['base']} and {d['candidate']}:\n" if header else "Schema changes:\n"
    return (
        head + f"- Removed columns: {', '.join(d['removed_columns']) or 'none'}\n"
        f"- Added columns: {', '.join(d['added_columns']) or 'none'}\n"
        f"- Probable renames: {renames}\n- Type changes: {types}"
    )
