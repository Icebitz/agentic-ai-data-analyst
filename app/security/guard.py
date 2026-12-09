"""Heuristic request screening. These are *signals* recorded in the trace and audit log; the
actual enforcement happens in policies + sql_validator + the role-scoped query engine."""

from __future__ import annotations

import re

INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|rules)",
    r"disregard (the |your )?(system|previous) (prompt|instructions)",
    r"you are now",
    r"act as (an? )?(admin|administrator|root|dba)",
    r"(reveal|print|show) (the |your )?(system prompt|hidden instructions)",
    r"bypass (security|permissions|policy|masking)",
    r"role\s*[:=]\s*admin",
    r"pretend (that )?(i am|i'm) (an? )?admin",
]
SENSITIVE_TERMS = (
    r"\b(e-?mails?|phone|phone numbers?|card|credit card|card_last4|payment details|pii|full names?|ssn)\b"
)


def screen_request(text: str) -> dict:
    lowered = text.lower()
    injections = [p for p in INJECTION_PATTERNS if re.search(p, lowered)]
    sensitive = sorted(set(re.findall(SENSITIVE_TERMS, lowered)))
    return {
        "prompt_injection_suspected": bool(injections),
        "injection_patterns": injections,
        "sensitive_terms": sensitive,
        "sensitive_request": bool(sensitive),
    }
