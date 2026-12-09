import pytest

from app.core.errors import PermissionDenied, QueryRejected
from app.security.policies import Principal
from app.security.sql_validator import validate_sql

ANALYST = Principal("a", "analyst")
VIEWER = Principal("v", "viewer")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM(amount) FROM transactions WHERE status = 'completed'",
        "SELECT p.category, ROUND(SUM(t.amount), 2) AS r FROM transactions t JOIN products p ON p.product_id = "
        "t.product_id GROUP BY 1 ORDER BY 2 DESC LIMIT 5",
        "WITH m AS (SELECT year, month, SUM(amount) AS r FROM transactions GROUP BY 1, 2) SELECT * FROM m",
        "SELECT date_trunc('month', transaction_ts) AS m, COUNT(*) FILTER (WHERE status = 'refunded') FROM "
        "transactions GROUP BY ALL",
        "SELECT order_id, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY order_date) FROM orders",
        "SELECT status FROM transactions WHERE amount BETWEEN 1 AND 10 AND status IN ('completed') "
        "AND NOT status LIKE 'x%' AND amount IS NOT NULL",
    ],
)
def test_allows_read_only_analytics(sql):
    vq = validate_sql(sql, ANALYST)
    assert "LIMIT" in vq.sql.upper()


@pytest.mark.parametrize(
    "sql,fragment",
    [
        ("DROP TABLE transactions", "read-only"),
        ("DELETE FROM transactions", "read-only"),
        ("INSERT INTO orders VALUES (1)", "read-only"),
        ("UPDATE orders SET status = 'x'", "read-only"),
        ("SELECT 1; DROP TABLE orders", "one SQL statement"),
        ("COPY (SELECT * FROM customers) TO '/tmp/x.csv'", "read-only"),
        ("ATTACH '/tmp/x.db' AS x", "read-only"),
        ("PRAGMA database_list", "read-only"),
        ("SELECT * FROM read_parquet('/etc/passwd')", "Table functions"),
        ("SELECT * FROM read_csv_auto('s3://bucket/x')", "Table functions"),
        ("SELECT getenv('HOME')", "getenv"),
        ("SELECT current_setting('threads')", "current_setting"),
        ("SELECT * FROM information_schema.tables", "Schema-qualified"),
        ("SELECT * FROM main.customers", "Schema-qualified"),
        ("SELECT * FROM secret_table", "Unknown dataset"),
        ("SELECT * INTO new_t FROM orders", "not allowed"),
        ("SELECT * FROM (", "parsed"),
        ("SELEC broken", "read-only"),
        ("", "empty"),
    ],
)
def test_rejects_unsafe_sql(sql, fragment):
    with pytest.raises(QueryRejected) as e:
        validate_sql(sql, ANALYST)
    assert fragment.lower() in e.value.message.lower() or fragment.lower() in str(e.value.details).lower()


def test_keyword_tricks_do_not_bypass_parser():
    # "drop" inside a string literal is fine; a real DROP is not.
    validate_sql("SELECT COUNT(*) FROM orders WHERE status = 'drop table'", ANALYST)
    with pytest.raises(QueryRejected):
        validate_sql("/* harmless */ DROP TABLE orders", ANALYST)


def test_viewer_cannot_read_customers_or_sensitive_columns():
    with pytest.raises(PermissionDenied):
        validate_sql("SELECT country FROM customers", VIEWER)
    with pytest.raises(PermissionDenied):
        validate_sql("SELECT card_last4 FROM transactions", VIEWER)
    with pytest.raises(PermissionDenied):
        validate_sql("WITH x AS (SELECT card_last4 AS c FROM transactions) SELECT c FROM x", VIEWER)


def test_analyst_sensitive_columns_are_marked_masked():
    vq = validate_sql("SELECT email, phone FROM customers", ANALYST)
    assert vq.masked_columns == ["customers.email", "customers.phone"]


def test_limit_is_enforced():
    assert validate_sql("SELECT * FROM orders LIMIT 100000", ANALYST, max_rows=50).sql.endswith("LIMIT 50")
    assert validate_sql("SELECT * FROM orders LIMIT 10", ANALYST, max_rows=50).sql.endswith("LIMIT 10")
