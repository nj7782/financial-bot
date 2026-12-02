from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    category: str
    patterns: tuple[str, ...]
    recurring_hint: bool = False


RULES: tuple[Rule, ...] = (
    Rule("Income", ("payroll", "direct deposit", "salary", "acme corp", "employer"), False),
    Rule("Groceries", ("whole foods", "trader joe", "kroger", "safeway", "aldi", "costco"), False),
    Rule("Dining", ("starbucks", "chipotle", "mcdonald", "doordash", "ubereats", "cafe", "restaurant"), False),
    Rule("Transport", ("uber", "lyft", "shell", "chevron", "parking", "metro", "transit"), False),
    Rule("Shopping", ("amazon", "target", "walmart", "best buy", "ikea"), False),
    Rule("Subscriptions", ("netflix", "spotify", "icloud", "adobe", "github", "notion", "openai"), True),
    Rule("Entertainment", ("amc", "cinema", "steam", "playstation", "ticketmaster"), False),
    Rule("Utilities", ("electric", "pg&e", "comcast", "verizon", "at&t", "water bill"), True),
    Rule("Rent", ("rent", "landlord", "apartments.com"), True),
    Rule("Health", ("pharmacy", "cvs", "walgreens", "dentist", "clinic"), False),
    Rule("Transfers", ("venmo", "zelle", "paypal", "transfer"), False),
)


def categorize_merchant(merchant: str, fallback: str = "Uncategorized") -> tuple[str, bool]:
    text = merchant.lower()
    for rule in RULES:
        for pattern in rule.patterns:
            if re.search(rf"\b{re.escape(pattern)}\b", text) or pattern in text:
                return rule.category, rule.recurring_hint
    return fallback, False
