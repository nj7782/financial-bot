from __future__ import annotations

import os
import re
from datetime import date

import httpx

from financial_bot.db import Ledger, month_bounds
from financial_bot.insights import can_afford, detect_subscriptions, summarize_month, weekly_recap
from financial_bot.models import ChatReply, Insight


def _money(value: float) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.2f}"


class MoneyCoach:
    """Cleo / Monarch / Copilot-style chat coach over local ledger data."""

    def __init__(self, ledger: Ledger) -> None:
        self.ledger = ledger

    def reply(self, message: str) -> ChatReply:
        text = message.strip()
        lower = text.lower()

        if not text:
            return ChatReply(answer="Ask me about spending, budgets, subscriptions, or whether you can afford something.")

        if any(k in lower for k in ("help", "what can you", "commands")):
            return ChatReply(
                answer=(
                    "Try:\n"
                    "• how's my month / summary\n"
                    "• where is my money going\n"
                    "• subscriptions\n"
                    "• weekly recap\n"
                    "• can I afford $40 dining\n"
                    "• set budget groceries 450\n"
                    "• show dining transactions"
                )
            )

        if m := re.search(r"set budget\s+([a-zA-Z &]+)\s+\$?([0-9]+(?:\.[0-9]+)?)", lower):
            category = m.group(1).strip().title()
            limit = float(m.group(2))
            self.ledger.set_budget(category, limit)
            return ChatReply(
                answer=f"Got it — {category} budget is now {_money(limit)} / month.",
                insights=[Insight(kind="success", title="Budget updated", detail=f"{category}: {_money(limit)}")],
            )

        if "subscription" in lower or "recurring" in lower:
            subs = detect_subscriptions(self.ledger)
            if not subs:
                return ChatReply(answer="I don't see clear subscriptions yet. Import more history or mark recurring merchants.")
            lines = [f"• {s['merchant']} — ~{_money(s['typical_amount'])}/mo ({s['category']})" for s in subs[:8]]
            total = sum(s["typical_amount"] for s in subs)
            return ChatReply(
                answer=f"Found {len(subs)} subscriptions (~{_money(total)} / month):\n" + "\n".join(lines),
                insights=[Insight(kind="info", title="Subscriptions", detail=f"{len(subs)} merchants, {_money(total)}/mo")],
            )

        if "weekly" in lower or "recap" in lower or "this week" in lower:
            insights = weekly_recap(self.ledger)
            answer = "Weekly recap:\n" + "\n".join(f"• {i.title}: {i.detail}" for i in insights)
            return ChatReply(answer=answer, insights=insights)

        if m := re.search(r"(?:can i afford|afford)\s+\$?([0-9]+(?:\.[0-9]+)?)\s*([a-zA-Z ]+)?", lower):
            amount = float(m.group(1))
            category = (m.group(2) or "").strip().title() or None
            insight = can_afford(self.ledger, amount, category)
            return ChatReply(answer=f"{insight.title}. {insight.detail}", insights=[insight])

        if "category" in lower or "where" in lower or "going" in lower or "breakdown" in lower:
            snap = summarize_month(self.ledger)
            if not snap.by_category:
                return ChatReply(answer="No spending recorded this month yet.")
            lines = [f"• {cat}: {_money(amt)}" for cat, amt in list(snap.by_category.items())[:8]]
            return ChatReply(
                answer=f"Spending breakdown for {snap.month}:\n" + "\n".join(lines),
                insights=snap.insights[:3],
            )

        if m := re.search(r"show\s+([a-zA-Z &]+)\s+transactions?", lower):
            category = m.group(1).strip().title()
            start, end = month_bounds(date.today())
            txs = self.ledger.list_transactions(start=start, end=end, category=category, limit=12)
            if not txs:
                return ChatReply(answer=f"No {category} transactions this month.")
            lines = [
                f"• {t.booked_on.isoformat()}  {t.merchant:<22} {_money(t.amount)}"
                for t in txs
            ]
            return ChatReply(answer=f"Recent {category} transactions:\n" + "\n".join(lines))

        if any(k in lower for k in ("summary", "month", "cash flow", "how am i", "overview", "status")):
            snap = summarize_month(self.ledger)
            answer = (
                f"{snap.month} so far\n"
                f"• Income   {_money(snap.income)}\n"
                f"• Spending {_money(snap.spending)}\n"
                f"• Net      {_money(snap.net)}\n"
            )
            if snap.insights:
                answer += "\nHighlights:\n" + "\n".join(f"• {i.title}: {i.detail}" for i in snap.insights[:4])
            return ChatReply(answer=answer, insights=snap.insights)

        # Optional LLM polish when OPENAI_API_KEY is present
        llm = self._maybe_llm(text)
        if llm:
            return llm

        snap = summarize_month(self.ledger)
        return ChatReply(
            answer=(
                "I can answer with your ledger data. Try \"how's my month\", "
                "\"subscriptions\", or \"can I afford $25 coffee\".\n\n"
                f"Quick pulse for {snap.month}: spent {_money(snap.spending)}, net {_money(snap.net)}."
            ),
            insights=snap.insights[:2],
        )

    def _maybe_llm(self, message: str) -> ChatReply | None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            return None
        snap = summarize_month(self.ledger)
        context = {
            "month": snap.month,
            "income": snap.income,
            "spending": snap.spending,
            "net": snap.net,
            "by_category": snap.by_category,
            "subscriptions": snap.subscriptions[:6],
            "budgets": snap.budgets,
            "insights": [i.model_dump() for i in snap.insights[:5]],
        }
        model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are Cinch, a helpful personal finance coach like Cleo/Monarch/Copilot. "
                        "Use only the provided ledger JSON. Be concise, concrete, and never claim to move money. "
                        "This is informational, not financial advice."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Ledger JSON:\n{context}\n\nUser question:\n{message}",
                },
            ],
            "temperature": 0.3,
        }
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(
                    f"{base.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"].strip()
            return ChatReply(answer=content, insights=snap.insights[:3])
        except Exception:
            return None
