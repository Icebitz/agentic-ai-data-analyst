"""Generate deterministic synthetic enterprise datasets.

Outputs:
  data/raw/<table>.csv            raw extracts (input for the PySpark CSV->Parquet job)
  data/manifest.json              ground truth for the issues injected into transactions_v2

Usage: python -m scripts.generate_data [--seed 42]
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from app.core.config import get_settings

N_CUSTOMERS = 1_200
N_PRODUCTS = 60
N_ORDERS = 7_000
N_TRANSACTIONS = 10_000
START, END = date(2025, 1, 1), date(2026, 11, 30)

# Disjoint sets of issues injected into transactions_v2.
V2_ISSUES = {"missing": 120, "amount_changed": 150, "null_amount": 40, "null_customer": 60, "duplicated": 80}

FIRST = [
    "Ava",
    "Liam",
    "Noah",
    "Emma",
    "Mia",
    "Lucas",
    "Zoe",
    "Ethan",
    "Aria",
    "Mason",
    "Leo",
    "Chloe",
    "Ivy",
    "Owen",
    "Ruby",
    "Theo",
    "Nora",
    "Kai",
    "Elena",
    "Omar",
]
LAST = [
    "Smith",
    "Patel",
    "Garcia",
    "Kim",
    "Nguyen",
    "Muller",
    "Rossi",
    "Silva",
    "Cohen",
    "Okafor",
    "Tanaka",
    "Novak",
    "Larsen",
    "Haddad",
    "Moreau",
]
COUNTRIES = ["US", "GB", "DE", "FR", "IN", "BR", "CA", "AU", "JP", "NL"]
CATEGORIES = {
    "Electronics": (80, 900),
    "Home": (15, 250),
    "Office": (5, 120),
    "Sports": (20, 300),
    "Beauty": (8, 90),
    "Books": (8, 60),
}
ADJ = ["Pro", "Ultra", "Smart", "Classic", "Eco", "Prime", "Nova", "Flex", "Aero", "Core"]


def _dates(rng: np.random.Generator, n: int) -> np.ndarray:
    days = pd.date_range(START, END, freq="D")
    t = np.linspace(0, 1, len(days))
    weight = (1 + 0.6 * t) * np.where(days.month.isin([11, 12]), 1.5, 1.0)
    return rng.choice(days.values, size=n, p=weight / weight.sum())


def generate(seed: int) -> tuple[dict[str, pd.DataFrame], dict]:
    rng = np.random.default_rng(seed)

    # customers ---------------------------------------------------------------
    cid = np.arange(1, N_CUSTOMERS + 1)
    first = rng.choice(FIRST, N_CUSTOMERS)
    last = rng.choice(LAST, N_CUSTOMERS)
    customers = pd.DataFrame(
        {
            "customer_id": cid,
            "full_name": [f"{f} {lname}" for f, lname in zip(first, last, strict=True)],
            "email": [
                f"{f.lower()}.{lname.lower()}{i}@example.com"
                for f, lname, i in zip(first, last, cid, strict=True)
            ],
            "phone": [f"+1-555-{rng.integers(100, 999)}-{rng.integers(1000, 9999)}" for _ in cid],
            "country": rng.choice(
                COUNTRIES, N_CUSTOMERS, p=[0.35, 0.12, 0.1, 0.08, 0.1, 0.06, 0.07, 0.05, 0.04, 0.03]
            ),
            "segment": rng.choice(["consumer", "smb", "enterprise"], N_CUSTOMERS, p=[0.7, 0.22, 0.08]),
            "signup_date": pd.to_datetime(rng.choice(pd.date_range("2022-01-01", END), N_CUSTOMERS)).date,
        }
    )

    # products ----------------------------------------------------------------
    cats = rng.choice(list(CATEGORIES), N_PRODUCTS)
    products = pd.DataFrame(
        {
            "product_id": np.arange(1, N_PRODUCTS + 1),
            "product_name": [
                f"{rng.choice(ADJ)} {c[:-1] if c.endswith('s') else c} {i:02d}" for i, c in enumerate(cats, 1)
            ],
            "category": cats,
            "unit_price": [round(float(rng.uniform(*CATEGORIES[c])), 2) for c in cats],
            "launched_date": pd.to_datetime(
                rng.choice(pd.date_range("2021-01-01", "2025-06-30"), N_PRODUCTS)
            ).date,
        }
    )

    # orders ------------------------------------------------------------------
    orders = pd.DataFrame(
        {
            "order_id": np.arange(100_001, 100_001 + N_ORDERS),
            "customer_id": rng.integers(1, N_CUSTOMERS + 1, N_ORDERS),
            "order_date": pd.to_datetime(_dates(rng, N_ORDERS)).date,
            "channel": rng.choice(["web", "mobile", "store", "partner"], N_ORDERS, p=[0.45, 0.3, 0.15, 0.1]),
            "status": rng.choice(["completed", "cancelled", "returned"], N_ORDERS, p=[0.9, 0.04, 0.06]),
        }
    ).sort_values(["order_date", "order_id"], ignore_index=True)

    # transactions ------------------------------------------------------------
    order_idx = np.concatenate([np.arange(N_ORDERS), rng.integers(0, N_ORDERS, N_TRANSACTIONS - N_ORDERS)])
    o = orders.iloc[order_idx].reset_index(drop=True)
    pidx = rng.integers(0, N_PRODUCTS, N_TRANSACTIONS)
    unit_price = products["unit_price"].to_numpy()[pidx]
    qty = rng.choice([1, 1, 1, 2, 2, 3, 4, 5], N_TRANSACTIONS)
    discount = rng.choice([0, 0.05, 0.1, 0.15], N_TRANSACTIONS, p=[0.6, 0.2, 0.15, 0.05])
    method = rng.choice(
        ["card", "paypal", "bank_transfer", "gift_card"], N_TRANSACTIONS, p=[0.6, 0.25, 0.1, 0.05]
    )
    secs = rng.integers(8 * 3600, 23 * 3600, N_TRANSACTIONS)
    ts = pd.to_datetime(o["order_date"]) + pd.to_timedelta(secs, unit="s")
    status = o["status"].map({"completed": "completed", "cancelled": "failed", "returned": "refunded"})

    tx = pd.DataFrame(
        {
            "order_id": o["order_id"],
            "customer_id": o["customer_id"],
            "product_id": products["product_id"].to_numpy()[pidx],
            "quantity": qty,
            "unit_price": unit_price,
            "amount": np.round(qty * unit_price * (1 - discount), 2),
            "currency": "USD",
            "payment_method": method,
            "card_last4": [f"{rng.integers(0, 10000):04d}" if m == "card" else None for m in method],
            "status": status,
            "transaction_ts": ts,
        }
    ).sort_values(["transaction_ts", "order_id"], ignore_index=True)
    tx.insert(0, "transaction_id", [f"TXN-{i:06d}" for i in range(1, N_TRANSACTIONS + 1)])

    # transactions_v2 with injected, disjoint issues ---------------------------
    perm = rng.permutation(N_TRANSACTIONS)
    sets, pos = {}, 0
    for issue, n in V2_ISSUES.items():
        sets[issue] = np.sort(perm[pos : pos + n])
        pos += n

    v2 = tx.copy()
    v2["discount_amount"] = np.round(v2["quantity"] * v2["unit_price"] - v2["amount"], 2)
    factor = np.where(
        rng.random(len(sets["amount_changed"])) < 0.5,
        rng.uniform(0.75, 0.95, len(sets["amount_changed"])),
        rng.uniform(1.05, 1.25, len(sets["amount_changed"])),
    )
    v2.loc[sets["amount_changed"], "amount"] = np.round(v2.loc[sets["amount_changed"], "amount"] * factor, 2)
    v2["amount"] = v2["amount"].astype("Float64")
    v2.loc[sets["null_amount"], "amount"] = pd.NA
    v2["customer_id"] = v2["customer_id"].astype("Int64")
    v2.loc[sets["null_customer"], "customer_id"] = pd.NA
    dupes = v2.loc[sets["duplicated"]]
    v2 = v2.drop(index=sets["missing"])
    v2 = pd.concat([v2, dupes]).sort_values(
        ["transaction_ts", "transaction_id"], kind="stable", ignore_index=True
    )
    v2 = v2.drop(columns=["currency"]).rename(columns={"payment_method": "payment_type"})
    v2["quantity"] = v2["quantity"].astype(str)  # INT -> STRING type change
    v2["transaction_ts"] = v2["transaction_ts"].dt.strftime("%Y-%m-%dT%H:%M:%S")  # TIMESTAMP -> STRING

    ids = tx["transaction_id"].to_numpy()
    manifest = {
        "seed": seed,
        "generated_for_reference_date": str(get_settings().reference_date),
        "row_counts": {
            "customers": len(customers),
            "products": len(products),
            "orders": len(orders),
            "transactions": len(tx),
            "transactions_v2": len(v2),
        },
        "transactions_v2_issues": {
            "missing_records": len(sets["missing"]),
            "duplicate_records": len(sets["duplicated"]),
            "changed_amounts": len(sets["amount_changed"]),
            "null_amounts": len(sets["null_amount"]),
            "null_customer_ids": len(sets["null_customer"]),
            "schema_changes": {
                "removed_columns": ["currency", "payment_method"],
                "added_columns": ["discount_amount", "payment_type"],
                "renamed_columns": {"payment_method": "payment_type"},
                "type_changes": {"quantity": "integer -> string", "transaction_ts": "timestamp -> string"},
            },
        },
        "issue_ids": {k: ids[v].tolist() for k, v in sets.items()},
    }
    return {
        "customers": customers,
        "products": products,
        "orders": orders,
        "transactions": tx,
        "transactions_v2": v2,
    }, manifest


def write_raw(frames: dict[str, pd.DataFrame], manifest: dict, data_dir: Path) -> None:
    raw = data_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for name, df in frames.items():
        out = df.copy()
        for col in out.columns:
            if pd.api.types.is_datetime64_any_dtype(out[col]):
                out[col] = out[col].dt.strftime("%Y-%m-%d %H:%M:%S")
        out.to_csv(raw / f"{name}.csv", index=False)
    (data_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=get_settings().random_seed)
    args = p.parse_args()
    data_dir = get_settings().data_dir
    started = datetime.now()
    frames, manifest = generate(args.seed)
    write_raw(frames, manifest, data_dir)
    took = (datetime.now() - started) / timedelta(seconds=1)
    print(
        json.dumps(
            {
                "status": "ok",
                "raw_dir": str(data_dir / "raw"),
                "rows": manifest["row_counts"],
                "seconds": round(took, 2),
            }
        )
    )


if __name__ == "__main__":
    main()
