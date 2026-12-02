from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from financial_bot.ai import detect_anomalies, narrative_coach, recommend_cuts, savings_projection
from financial_bot.db import Ledger
from financial_bot.insights import summarize_month
from financial_bot.models import Transaction


def _seed(tmp_path: Path) -> Ledger:
    db = Ledger(tmp_path / "ai.db")
    today = date.today()
    start = today.replace(day=1)
    db.add_many(
        [
            Transaction(booked_on=start, merchant="Payroll", amount=5000, category="Income"),
            Transaction(booked_on=start, merchant="Rent", amount=-1500, category="Rent", is_recurring=True),
            Transaction(booked_on=start + timedelta(days=1), merchant="Chipotle", amount=-40, category="Dining"),
            Transaction(booked_on=start + timedelta(days=2), merchant="Chipotle", amount=-35, category="Dining"),
            Transaction(booked_on=start + timedelta(days=3), merchant="Chipotle", amount=-120, category="Dining"),
            Transaction(booked_on=start + timedelta(days=1), merchant="Netflix", amount=-16, category="Subscriptions", is_recurring=True),
            Transaction(booked_on=start - timedelta(days=20), merchant="Netflix", amount=-16, category="Subscriptions", is_recurring=True),
            Transaction(booked_on=start + timedelta(days=2), merchant="Amazon", amount=-90, category="Shopping"),
        ]
    )
    return db


def test_recommend_cuts_targets_discretionary(tmp_path: Path) -> None:
    ledger = _seed(tmp_path)
    snap = summarize_month(ledger)
    cuts = recommend_cuts(snap, target_savings=80)
    assert cuts
    assert all(a.monthly_impact > 0 for a in cuts)


def test_detect_anomalies_finds_chipotle_spike(tmp_path: Path) -> None:
    ledger = _seed(tmp_path)
    anomalies = detect_anomalies(ledger)
    assert any("Chipotle" in a.title for a in anomalies)


def test_narrative_coach_savings_plan(tmp_path: Path) -> None:
    ledger = _seed(tmp_path)
    answer, insights = narrative_coach(ledger, "how can I save money this month?")
    assert "plan" in answer.lower() or "cut" in answer.lower() or "trim" in answer.lower()
    assert insights


def test_savings_projection_math() -> None:
    insight = savings_projection(100, months=6)
    assert "600" in insight.detail
