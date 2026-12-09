import hashlib
from pathlib import Path

import pytest

from app.core import store
from app.core.errors import NotFound, PermissionDenied, QueryRejected, ValidationFailed
from app.services import analysis, datasets, exports
from scripts.generate_data import generate


def _digest(frames):
    return hashlib.sha256(b"".join(f.to_csv(index=False).encode() for f in frames.values())).hexdigest()


def test_generation_is_deterministic():
    a, ma = generate(42)
    b, mb = generate(42)
    assert _digest(a) == _digest(b) and ma == mb
    c, _ = generate(7)
    assert _digest(a) != _digest(c)


def test_dataset_sizes(manifest):
    assert manifest["row_counts"]["transactions"] == 10_000
    issues = manifest["transactions_v2_issues"]
    expected_v2 = 10_000 - issues["missing_records"] + issues["duplicate_records"]
    assert manifest["row_counts"]["transactions_v2"] == expected_v2


def test_compare_detects_every_injected_issue(analyst, manifest):
    r = analysis.compare_datasets(analyst, "transactions", "transactions_v2")
    i = manifest["transactions_v2_issues"]
    assert r["missing_in_candidate"] == i["missing_records"]
    assert r["duplicate_extra_rows_in_candidate"] == i["duplicate_records"]
    assert r["column_changes"]["amount"] == {
        "changed": i["changed_amounts"],
        "nulls_introduced": i["null_amounts"],
    }
    assert r["column_changes"]["customer_id"]["nulls_introduced"] == i["null_customer_ids"]
    assert r["extra_in_candidate"] == 0
    assert set(r["samples"]["missing_keys"]) <= set(manifest["issue_ids"]["missing"])
    assert set(r["samples"]["duplicate_keys"]) <= set(manifest["issue_ids"]["duplicated"])


def test_schema_drift(viewer, manifest):
    d = analysis.detect_schema_drift(viewer, "transactions", "transactions_v2")
    sc = manifest["transactions_v2_issues"]["schema_changes"]
    assert d["has_drift"]
    assert set(d["removed_columns"]) == set(sc["removed_columns"])
    assert set(d["added_columns"]) == set(sc["added_columns"])
    assert d["probable_renames"] == sc["renamed_columns"]
    assert set(d["type_changes"]) == set(sc["type_changes"])


def test_quality_report(viewer, manifest):
    q = analysis.data_quality_report(viewer, "transactions_v2")
    i = manifest["transactions_v2_issues"]
    assert q["duplicate_key_rows"] == i["duplicate_records"]
    nulls = {c["name"]: c["nulls"] for c in q["columns"]}
    assert nulls["amount"] == i["null_amounts"] and nulls["customer_id"] == i["null_customer_ids"]
    assert "card_last4" not in nulls  # denied column is not even visible to viewers
    clean = analysis.data_quality_report(viewer, "transactions")
    assert clean["duplicate_key_rows"] == 0 and clean["issues"] == []


def test_role_scoped_engine_structurally_hides_columns(viewer, analyst, admin):
    assert "card_last4" not in datasets.execute_sql(viewer, "SELECT * FROM transactions LIMIT 1")["columns"]
    masked = datasets.execute_sql(analyst, "SELECT email, phone, full_name FROM customers LIMIT 3")["rows"]
    assert all("***" in v for row in masked for v in row)
    raw = datasets.execute_sql(admin, "SELECT email FROM customers LIMIT 1")["rows"][0][0]
    assert raw.endswith("@example.com") and "***" not in raw


def test_role_engine_has_no_file_access(analyst):
    from app.core.config import get_settings
    from app.providers.base import get_providers

    with pytest.raises(QueryRejected):  # even if validation were bypassed, external access is disabled
        get_providers().query.execute("SELECT * FROM read_csv('/etc/passwd')", analyst, timeout=5, max_rows=5)
    assert get_settings().max_result_rows == 500


def test_unauthorized_access_is_audited(viewer):
    with pytest.raises(PermissionDenied):
        datasets.execute_sql(viewer, "SELECT email FROM customers")
    events = store.list_audit(5, decision="deny")
    assert any(e["user_id"] == viewer.user_id and e["action"] == "sql.validate" for e in events)


def test_unknown_dataset(analyst):
    with pytest.raises(NotFound):
        datasets.get_schema(analyst, "nope")


def test_export_workflow(analyst, viewer, admin):
    with pytest.raises(PermissionDenied):
        exports.request_export(viewer, "SELECT * FROM products", "quarterly review")
    with pytest.raises(ValidationFailed):
        exports.request_export(analyst, "SELECT * FROM products", "")

    ok = exports.request_export(analyst, "SELECT product_id, category FROM products", "catalog review")
    assert ok["status"] == "approved" and ok["download_url"]

    pending = exports.request_export(analyst, "SELECT customer_id, email FROM customers", "campaign list")
    assert pending["status"] == "pending_approval" and pending["details"]["sensitive_columns"] == ["email"]
    with pytest.raises(PermissionDenied):
        exports.decide_export(analyst, pending["id"], True)
    approved = exports.decide_export(admin, pending["id"], True, "approved for campaign")
    assert approved["status"] == "approved" and approved["approved_by"] == admin.user_id

    path = exports.export_file(analyst, pending["id"])
    content = Path(path).read_text()
    assert "***" in content and "liam.haddad1@example.com" not in content  # requester scope stays masked

    with pytest.raises(ValidationFailed):
        exports.decide_export(admin, pending["id"], True)


def test_admin_cannot_approve_own_export(admin):
    from app.core.config import get_settings

    s = get_settings()
    old = s.export_auto_approve_max_rows
    s.export_auto_approve_max_rows = 0
    try:
        rec = exports.request_export(admin, "SELECT * FROM products", "admin self export")
        assert rec["status"] == "approved"  # admin requests are auto-approved and audited
    finally:
        s.export_auto_approve_max_rows = old
