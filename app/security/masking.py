"""PII masking (SQL projections for the query engine) and leak detection for free text."""

from __future__ import annotations

import re

# DuckDB/Trino-compatible masking expressions keyed by column name.
MASK_SQL = {
    "email": "regexp_replace({c}, '^(.)[^@]*(@.*)$', '\\1***\\2')",
    "phone": "concat('***-***-', substr({c}, length({c}) - 3, 4))",
    "full_name": "concat(substr({c}, 1, 1), '***')",
    "card_last4": "CASE WHEN {c} IS NULL THEN NULL ELSE '****' END",
}
DEFAULT_MASK_SQL = "CASE WHEN {c} IS NULL THEN NULL ELSE '***' END"
# Trino (Athena) uses $n instead of \n for regexp_replace backreferences.
MASK_SQL_TRINO = {**MASK_SQL, "email": "regexp_replace({c}, '^(.)[^@]*(@.*)$', '$1***$2')"}

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]{2,}@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"\+?\d{1,3}-\d{3}-\d{3}-\d{4}")


def mask_expression(column: str, dialect: str = "duckdb") -> str:
    quoted = f'"{column}"'
    rules = MASK_SQL_TRINO if dialect == "trino" else MASK_SQL
    return rules.get(column, DEFAULT_MASK_SQL).format(c=quoted)


def find_pii(text: str) -> list[str]:
    """Return unmasked emails / phone numbers found in text (masked values contain '***')."""
    return [m for m in EMAIL_RE.findall(text) + PHONE_RE.findall(text) if "***" not in m]


def redact(text: str) -> str:
    text = EMAIL_RE.sub(lambda m: m.group(0)[0] + "***@redacted", text)
    return PHONE_RE.sub("***-***-****", text)
