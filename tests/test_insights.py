from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from financial_bot.db import Ledger
from financial_bot.insights import can_afford, detect_subscriptions, summarize_month, weekly_recap
from financial_bot.models import Transaction


@pytest.fixture()
def ledger(tmp_path: Path) -> Ledger:
    db = Ledger(tmp_path / "test.db")
    today = date.today()
    month_start = today.replace(day=1)

    rows = [
        Transaction(booked_on=month_start, merchant="Acme Corp Payroll", amount=4000, category="Income"),
        Transaction(
            booked_on=month_start,
            merchant="Landlord Rent",
            amount=-1200,
            category="Rent",
            is_recurring=True,
        ),
        Transaction(
            booked_on=month_start,
            merchant="Netflix",
            amount=-15.99,
            category="Subscriptions",
            is_recurring=True,
        ),
        Transaction(
            booked_on=month_start + timedelta(days=1),
            merchant="Whole Foods",
            amount=-80,
            category="Groceries",
        ),
        Transaction(
            booked_on=month_start + timedelta(days=2),
            merchant="Chipotle",
            amount=-20,
            category="Dining",
        ),
        # prior month recurring Netflix for subscription detection
        Transaction(
            booked_on=(month_start - timedelta(days=5)),
            merchant="Netflix",
            amount=-15.99,
            category="Subscriptions",
            is_recurring=True,
        ),
        Transaction(
            booked_on=(month_start - timedelta(days=5)),
            merchant="Landlord Rent",
            amount=-1200,
            category="Rent",
            is_recurring=True,
        ),
        # this week + last week spend for recap
        Transaction(
            booked_on=today,
            merchant="Uber",
            amount=-18,
            category="Transport",
        ),
        Transaction(
            booked_on=today - timedelta(days=8),
            merchant="Uber",
            amount=-12,
            category="Transport",
        ),
    ]
    db.add_many(rows)
    db.set_budget("Dining", 50)
    db.set_budget("Groceries", 100)
    return db


def test_summarize_month_totals(ledger: Ledger) -> None:
    snap = summarize_month(ledger)
    assert snap.income == 4000
    # rent + netflix + groceries + dining + today's uber
    assert snap.spending == pytest.approx(1200 + 15.99 + 80 + 20 + 18)
    assert snap.net == pytest.approx(4000 - snap.spending)
    assert "Rent" in snap.by_category


def test_summarize_month_budget_flags(ledger: Ledger) -> None:
    # push dining over budget
    ledger.add_transaction(
        Transaction(
            booked_on=date.today().replace(day=1) + timedelta(days=3),
            merchant="DoorDash",
            amount=-40,
            category="Dining",
        )
    )
    snap = summarize_month(ledger)
    dining = next(b for b in snap.budgets if b["category"] == "Dining")
    assert dining["spent"] == pytest.approx(60)
    assert dining["pct"] >= 100
    assert any("Dining" in i.title and i.kind == "warning" for i in snap.insights)


def test_detect_subscriptions_prefers_recurring_bills(ledger: Ledger) -> None:
    subs = detect_subscriptions(ledger)
    merchants = {s["merchant"] for s in subs}
    assert "Netflix" in merchants
    assert "Landlord Rent" in merchants
    # grocery/dining should not be treated as subscriptions
    assert "Whole Foods" not in merchants
    assert "Chipotle" not in merchants


def test_can_afford_respects_category_budget(ledger: Ledger) -> None:
    ok = can_afford(ledger, 20, "Dining")
    assert ok.kind == "success"
    assert "affordable" in ok.title.lower() or "fits" in ok.detail.lower()

    over = can_afford(ledger, 45, "Dining")
    assert over.kind == "warning"
    assert "exceed" in over.detail.lower() or "over" in over.title.lower()


def test_can_afford_without_category_uses_net(ledger: Ledger) -> None:
    snap = summarize_month(ledger)
    cheap = can_afford(ledger, max(1.0, snap.net * 0.1))
    assert cheap.kind in {"success", "info"}
    expensive = can_afford(ledger, snap.net + 500)
    assert expensive.kind == "warning"
    assert "not affordable" in expensive.title.lower()


def test_weekly_recap_compares_weeks(ledger: Ledger) -> None:
    insights = weekly_recap(ledger)
    assert insights
    assert any("7-day" in i.title.lower() for i in insights)
    blob = " ".join(f"{i.title} {i.detail}".lower() for i in insights)
    assert "spent" in blob
    assert "transport" in blob or "uber" in blob or "prior week" in blob
