"""Static dataset contracts: descriptions, keys, partitioning and column sensitivity tags.

Physical column types are discovered from the Parquet files (local) or Glue (AWS); this module
holds the governance metadata that a data steward would own.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DatasetDef:
    name: str
    description: str
    primary_key: str
    partition_keys: tuple[str, ...] = ()
    tags: dict[str, str] = field(default_factory=dict)  # column -> sensitivity tag
    column_docs: dict[str, str] = field(default_factory=dict)
    domain: str = "sales"


DATASETS: dict[str, DatasetDef] = {
    d.name: d
    for d in [
        DatasetDef(
            name="customers",
            description="Customer master data. Contains PII (name, email, phone).",
            primary_key="customer_id",
            tags={"full_name": "pii", "email": "pii", "phone": "pii"},
            column_docs={"segment": "consumer | smb | enterprise", "country": "ISO country code"},
            domain="crm",
        ),
        DatasetDef(
            name="products",
            description="Product catalog with category and list price (USD).",
            primary_key="product_id",
        ),
        DatasetDef(
            name="orders",
            description="Order headers. status: completed | cancelled | returned.",
            primary_key="order_id",
        ),
        DatasetDef(
            name="transactions",
            description=(
                "Payment transactions (current production dataset), partitioned by year/month. "
                "Revenue = SUM(amount) WHERE status = 'completed'. Amounts are USD."
            ),
            primary_key="transaction_id",
            partition_keys=("year", "month"),
            tags={"card_last4": "payment"},
            column_docs={
                "status": "completed | refunded | failed",
                "amount": "net amount after discount, USD",
            },
        ),
        DatasetDef(
            name="transactions_v2",
            description=(
                "Candidate replacement for `transactions` produced by the new pipeline. Contains "
                "known data issues and schema changes; use for migration validation."
            ),
            primary_key="transaction_id",
            partition_keys=("year", "month"),
            tags={"card_last4": "payment"},
        ),
    ]
}

SENSITIVE_TAGS = frozenset({"pii", "payment"})
