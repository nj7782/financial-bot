"""Offline + optional-LLM intelligence layer for Cinch.

Gives the coach richer planning than keyword replies alone:
anomaly spotting, cut recommendations, savings projections, and
a grounded narrative built from the ledger snapshot.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import httpx

from financial_bot.db import Ledger, month_bounds
from financial_bot.insights import detect_subscriptions, summarize_month, weekly_recap
from financial_bot.models import Insight, Snapshot


def _money(value: float) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.2f}"


@dataclass
class PlanAction:
    title: str
    detail: str
    monthly_impact: float = 0.0


def build_context(ledger: Ledger, month_start: date | None = None) -> dict[str, Any]:
    snap = summarize_month(ledger, month_start)
    start, end = month_bounds(month_start or date.today())
    recent = ledger.list_transactions(start=start, end=end, limit=40)
    return {
        "snapshot": snap.model_dump(mode="json"),
        "weekly": [i.model_dump() for i in weekly_recap(ledger)],
        "subscriptions": detect_subscriptions(ledger),
        "recent_transactions": [
            {
                "date": t.booked_on.isoformat(),
                "merchant": t.merchant,
                "amount": t.amount,
                "category": t.category,
            }
            for t in recent
        ],
    }


def detect_anomalies(ledger: Ledger) -> list[Insight]:
    """Flag merchants that spiked vs their recent average."""
    end = date.today()
    start = end - timedelta(days=45)
    txs = [t for t in ledger.list_transactions(start=start, limit=5000) if t.amount < 0]
    by_merchant: dict[str, list[float]] = {}
    for t in txs:
        by_merchant.setdefault(t.merchant, []).append(-t.amount)

    insights: list[Insight] = []
    for merchant, amounts in by_merchant.items():
        if len(amounts) < 3:
            continue
        latest = amounts[0]  # list_transactions is newest-first
        baseline = sum(amounts[1:]) / len(amounts[1:])
        if baseline <= 0:
            continue
        if latest >= baseline * 1.75 and latest - baseline >= 15:
            insights.append(
                Insight(
                    kind="warning",
                    title=f"Spike at {merchant}",
                    detail=(
                        f"Latest charge {_money(latest)} is "
                        f"{(latest / baseline):.1f}x the recent average {_money(baseline)}."
                    ),
                )
            )
    return insights[:5]


def recommend_cuts(snap: Snapshot, target_savings: float = 100.0) -> list[PlanAction]:
    """Suggest discretionary cuts to free ~target_savings / month."""
    discretionary = {"Dining", "Shopping", "Entertainment", "Subscriptions"}
    actions: list[PlanAction] = []
    remaining = target_savings
    for cat, spent in snap.by_category.items():
        if cat not in discretionary or spent <= 0 or remaining <= 0:
            continue
        cut = min(spent * 0.2, remaining)
        if cut < 5:
            continue
        actions.append(
            PlanAction(
                title=f"Trim {cat}",
                detail=f"Cut ~20% of {_money(spent)} ({_money(cut)}/mo) without touching rent/utilities.",
                monthly_impact=round(cut, 2),
            )
        )
        remaining -= cut
    for sub in snap.subscriptions:
        if sub["category"] != "Subscriptions":
            continue
        if sub["typical_amount"] < 8:
            continue
        actions.append(
            PlanAction(
                title=f"Review {sub['merchant']}",
                detail=f"Recurring {_money(sub['typical_amount'])}/mo — worth keeping?",
                monthly_impact=round(sub["typical_amount"], 2),
            )
        )
    return actions[:5]


def savings_projection(monthly_save: float, months: int = 6) -> Insight:
    total = monthly_save * months
    return Insight(
        kind="success" if monthly_save > 0 else "info",
        title=f"{months}-month savings projection",
        detail=(
            f"Putting aside {_money(monthly_save)} / month lands about {_money(total)} "
            f"in {months} months (no interest assumed)."
        ),
    )


def narrative_coach(ledger: Ledger, question: str) -> tuple[str, list[Insight]]:
    """Deterministic grounded answer for open-ended money questions."""
    snap = summarize_month(ledger)
    anomalies = detect_anomalies(ledger)
    cuts = recommend_cuts(snap)
    q = question.lower()

    insights: list[Insight] = list(snap.insights[:3]) + anomalies[:2]
    lines: list[str] = []

    if any(k in q for k in ("save", "saving", "cut", "reduce", "budget help", "what should")):
        impact = sum(a.monthly_impact for a in cuts[:3])
        lines.append("Here's a practical plan from your ledger:")
        if cuts:
            for action in cuts[:4]:
                lines.append(f"• {action.title}: {action.detail}")
            lines.append("")
            proj = savings_projection(impact)
            lines.append(proj.detail)
            insights.append(proj)
        else:
            lines.append("• Discretionary categories look lean already — focus on holding rent/utilities steady.")
    elif any(k in q for k in ("anomal", "weird", "unusual", "spike", "fraud")):
        if anomalies:
            lines.append("Unusual activity vs your recent baseline:")
            for a in anomalies:
                lines.append(f"• {a.title}: {a.detail}")
        else:
            lines.append("No sharp merchant spikes in the last 45 days.")
        insights.extend(anomalies)
    elif any(k in q for k in ("invest", "emergency", "goal", "plan")):
        buffer = max(0.0, snap.net)
        monthly_spare = max(0.0, snap.income - snap.spending)
        lines.append(
            f"Cash buffer this month is {_money(buffer)} with ~{_money(monthly_spare)} spare vs income."
        )
        lines.append(
            "• Park 1–3 months of spending as an emergency baseline before aggressive investing."
        )
        if monthly_spare > 0:
            proj = savings_projection(min(monthly_spare * 0.5, 300))
            lines.append(f"• {proj.detail}")
            insights.append(proj)
        lines.append("• This is informational planning, not personalized investment advice.")
    else:
        lines.append(
            f"{snap.month}: income {_money(snap.income)}, spending {_money(snap.spending)}, "
            f"net {_money(snap.net)}."
        )
        if snap.by_category:
            top_cat, top_amt = next(iter(snap.by_category.items()))
            lines.append(f"Largest outflow is {top_cat} at {_money(top_amt)}.")
        if cuts:
            lines.append("Quick win:")
            lines.append(f"• {cuts[0].title}: {cuts[0].detail}")
        if anomalies:
            lines.append(f"Watch: {anomalies[0].title} — {anomalies[0].detail}")

    return "\n".join(lines), insights[:6]


def llm_coach(ledger: Ledger, question: str) -> str | None:
    """Optional OpenAI-compatible completion grounded on full context JSON."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None

    snap = summarize_month(ledger)
    context = build_context(ledger)
    context["anomalies"] = [i.model_dump() for i in detect_anomalies(ledger)]
    context["cut_plan"] = [
        {"title": a.title, "detail": a.detail, "monthly_impact": a.monthly_impact}
        for a in recommend_cuts(snap)
    ]

    model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    payload = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are Cinch, an AI money coach. Answer ONLY from the provided ledger JSON. "
                    "Be specific with dollar amounts and merchants. Suggest actions the user can take "
                    "themselves. Never claim you moved money, placed trades, or filed taxes. "
                    "Not financial advice — informational only."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Ledger context:\n{json.dumps(context, default=str)[:12000]}\n\n"
                    f"Question: {question}"
                ),
            },
        ],
    }
    try:
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(
                f"{base.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()
    except Exception:
        return None
