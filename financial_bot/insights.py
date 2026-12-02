from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import mean

from financial_bot.db import Ledger, month_bounds
from financial_bot.models import Insight, Snapshot, Transaction


def _money(value: float) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.2f}"


def filter_month(txs: list[Transaction], month_start: date) -> list[Transaction]:
    start, end = month_bounds(month_start)
    return [t for t in txs if start <= t.booked_on <= end]


def summarize_month(ledger: Ledger, month_start: date | None = None) -> Snapshot:
    month_start = (month_start or date.today()).replace(day=1)
    start, end = month_bounds(month_start)
    txs = ledger.list_transactions(start=start, end=end, limit=5000)
    income = sum(t.amount for t in txs if t.amount > 0)
    spending = sum(-t.amount for t in txs if t.amount < 0)
    by_category: dict[str, float] = defaultdict(float)
    for t in txs:
        if t.amount < 0:
            by_category[t.category] += -t.amount

    subscriptions = detect_subscriptions(ledger)
    budgets = []
    insights: list[Insight] = []
    for budget in ledger.list_budgets():
        spent = by_category.get(budget.category, 0.0)
        pct = (spent / budget.monthly_limit) if budget.monthly_limit else 0.0
        budgets.append(
            {
                "category": budget.category,
                "limit": budget.monthly_limit,
                "spent": round(spent, 2),
                "remaining": round(budget.monthly_limit - spent, 2),
                "pct": round(pct * 100, 1),
            }
        )
        if pct >= 1.0:
            insights.append(
                Insight(
                    kind="warning",
                    title=f"{budget.category} budget blown",
                    detail=f"Spent {_money(spent)} of {_money(budget.monthly_limit)} ({pct:.0%}).",
                )
            )
        elif pct >= 0.85:
            insights.append(
                Insight(
                    kind="warning",
                    title=f"{budget.category} nearly maxed",
                    detail=f"You're at {pct:.0%} of this month's {_money(budget.monthly_limit)} limit.",
                )
            )

    if spending > income and income > 0:
        insights.append(
            Insight(
                kind="warning",
                title="Cash flow negative",
                detail=f"Spending {_money(spending)} vs income {_money(income)} this month.",
            )
        )
    elif income > 0 and spending / income < 0.7:
        insights.append(
            Insight(
                kind="success",
                title="Healthy spend rate",
                detail=f"You're using {(spending / income):.0%} of income so far.",
            )
        )

    top = sorted(by_category.items(), key=lambda kv: kv[1], reverse=True)[:3]
    if top:
        joined = ", ".join(f"{k} {_money(v)}" for k, v in top)
        insights.append(
            Insight(
                kind="info",
                title="Top spend categories",
                detail=joined,
            )
        )

    if subscriptions:
        total = sum(s["typical_amount"] for s in subscriptions)
        insights.append(
            Insight(
                kind="info",
                title=f"{len(subscriptions)} subscriptions spotted",
                detail=f"About {_money(total)} / month in recurring charges.",
            )
        )

    return Snapshot(
        generated_at=datetime.now(),
        month=month_start.strftime("%Y-%m"),
        income=round(income, 2),
        spending=round(spending, 2),
        net=round(income - spending, 2),
        by_category={k: round(v, 2) for k, v in sorted(by_category.items(), key=lambda kv: -kv[1])},
        subscriptions=subscriptions,
        budgets=budgets,
        insights=insights,
    )


def detect_subscriptions(ledger: Ledger, lookback_days: int = 120) -> list[dict]:
    """Spot true recurring bills — prefer explicit flags / bill-like categories."""
    start = date.today() - timedelta(days=lookback_days)
    txs = [t for t in ledger.list_transactions(start=start, limit=5000) if t.amount < 0]
    bill_categories = {"Subscriptions", "Utilities", "Rent"}
    by_merchant: dict[str, list[Transaction]] = defaultdict(list)
    for t in txs:
        by_merchant[t.merchant.strip().lower()].append(t)

    found: list[dict] = []
    for _merchant, items in by_merchant.items():
        flagged = any(t.is_recurring for t in items)
        billish = items[0].category in bill_categories
        if not flagged and not billish:
            continue
        if len(items) < 2 and not flagged:
            continue
        amounts = sorted(-t.amount for t in items)
        if len(amounts) >= 2:
            spread = max(amounts) - min(amounts)
            if spread > max(2.0, 0.2 * mean(amounts)) and not flagged:
                continue
        dates = sorted(t.booked_on for t in items)
        gaps = [(dates[i] - dates[i - 1]).days for i in range(1, len(dates))]
        monthly_ish = flagged or (gaps and 25 <= mean(gaps) <= 35) or billish
        if not monthly_ish:
            continue
        display = items[0].merchant
        found.append(
            {
                "merchant": display,
                "category": items[0].category,
                "typical_amount": round(mean(amounts), 2),
                "occurrences": len(items),
                "last_seen": dates[-1].isoformat(),
            }
        )
    found.sort(key=lambda s: s["typical_amount"], reverse=True)
    return found


def can_afford(ledger: Ledger, amount: float, category: str | None = None) -> Insight:
    snap = summarize_month(ledger)
    remaining_cash = snap.net
    if category:
        budget_row = next((b for b in snap.budgets if b["category"].lower() == category.lower()), None)
        if budget_row:
            left = budget_row["remaining"]
            if amount <= left:
                return Insight(
                    kind="success",
                    title="Looks affordable",
                    detail=(
                        f"{_money(amount)} fits in {budget_row['category']} "
                        f"({_money(left)} left this month). Cash buffer {_money(remaining_cash)}."
                    ),
                )
            return Insight(
                kind="warning",
                title="Over category budget",
                detail=(
                    f"{_money(amount)} would exceed {budget_row['category']} by "
                    f"{_money(amount - left)}. Cash buffer {_money(remaining_cash)}."
                ),
            )
    if amount <= max(0.0, remaining_cash * 0.5):
        return Insight(
            kind="success",
            title="Probably fine",
            detail=f"{_money(amount)} is under half of this month's remaining net ({_money(remaining_cash)}).",
        )
    if amount <= remaining_cash:
        return Insight(
            kind="info",
            title="Tight but possible",
            detail=f"{_money(amount)} fits today's net ({_money(remaining_cash)}), but leaves little buffer.",
        )
    return Insight(
        kind="warning",
        title="Not affordable right now",
        detail=f"{_money(amount)} is above this month's net cash ({_money(remaining_cash)}).",
    )


def weekly_recap(ledger: Ledger) -> list[Insight]:
    end = date.today()
    start = end - timedelta(days=6)
    prev_start = start - timedelta(days=7)
    prev_end = start - timedelta(days=1)
    this_week = ledger.list_transactions(start=start, end=end, limit=5000)
    last_week = ledger.list_transactions(start=prev_start, end=prev_end, limit=5000)
    spend = sum(-t.amount for t in this_week if t.amount < 0)
    prev = sum(-t.amount for t in last_week if t.amount < 0)
    delta = spend - prev
    direction = "up" if delta > 0 else "down"
    insights = [
        Insight(
            kind="info",
            title="7-day spend",
            detail=f"Spent {_money(spend)} in the last 7 days ({direction} {_money(abs(delta))} vs prior week).",
        )
    ]
    by_cat: dict[str, float] = defaultdict(float)
    for t in this_week:
        if t.amount < 0:
            by_cat[t.category] += -t.amount
    if by_cat:
        top_cat, top_amt = max(by_cat.items(), key=lambda kv: kv[1])
        insights.append(
            Insight(
                kind="info",
                title="Biggest category this week",
                detail=f"{top_cat} at {_money(top_amt)}.",
            )
        )
    return insights
