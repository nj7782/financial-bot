from __future__ import annotations

import re
from datetime import date

from financial_bot.ai import llm_coach, narrative_coach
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
        self.history: list[tuple[str, str]] = []

    def reply(self, message: str) -> ChatReply:
        text = message.strip()
        lower = text.lower()

        if not text:
            return ChatReply(
                answer="Ask me about spending, budgets, subscriptions, savings plans, or whether you can afford something."
            )

        if any(k in lower for k in ("help", "what can you", "commands")):
            return ChatReply(
                answer=(
                    "Try:\n"
                    "• how's my month / summary\n"
                    "• where is my money going\n"
                    "• subscriptions\n"
                    "• weekly recap\n"
                    "• can I afford $40 dining\n"
                    "• how can I save $100\n"
                    "• any unusual spending?\n"
                    "• help me plan an emergency fund\n"
                    "• set budget groceries 450\n"
                    "• show dining transactions"
                )
            )

        if m := re.search(r"set budget\s+([a-zA-Z &]+)\s+\$?([0-9]+(?:\.[0-9]+)?)", lower):
            category = m.group(1).strip().title()
            limit = float(m.group(2))
            self.ledger.set_budget(category, limit)
            reply = ChatReply(
                answer=f"Got it — {category} budget is now {_money(limit)} / month.",
                insights=[Insight(kind="success", title="Budget updated", detail=f"{category}: {_money(limit)}")],
            )
            self._remember(text, reply.answer)
            return reply

        if "subscription" in lower or "recurring" in lower:
            subs = detect_subscriptions(self.ledger)
            if not subs:
                reply = ChatReply(
                    answer="I don't see clear subscriptions yet. Import more history or mark recurring merchants."
                )
            else:
                lines = [
                    f"• {s['merchant']} — ~{_money(s['typical_amount'])}/mo ({s['category']})"
                    for s in subs[:8]
                ]
                total = sum(s["typical_amount"] for s in subs)
                reply = ChatReply(
                    answer=f"Found {len(subs)} subscriptions (~{_money(total)} / month):\n" + "\n".join(lines),
                    insights=[
                        Insight(
                            kind="info",
                            title="Subscriptions",
                            detail=f"{len(subs)} merchants, {_money(total)}/mo",
                        )
                    ],
                )
            self._remember(text, reply.answer)
            return reply

        if "weekly" in lower or "recap" in lower or "this week" in lower:
            insights = weekly_recap(self.ledger)
            reply = ChatReply(
                answer="Weekly recap:\n" + "\n".join(f"• {i.title}: {i.detail}" for i in insights),
                insights=insights,
            )
            self._remember(text, reply.answer)
            return reply

        if m := re.search(r"(?:can i afford|afford)\s+\$?([0-9]+(?:\.[0-9]+)?)\s*([a-zA-Z ]+)?", lower):
            amount = float(m.group(1))
            category = (m.group(2) or "").strip().title() or None
            insight = can_afford(self.ledger, amount, category)
            reply = ChatReply(answer=f"{insight.title}. {insight.detail}", insights=[insight])
            self._remember(text, reply.answer)
            return reply

        if "category" in lower or "where" in lower or "going" in lower or "breakdown" in lower:
            snap = summarize_month(self.ledger)
            if not snap.by_category:
                reply = ChatReply(answer="No spending recorded this month yet.")
            else:
                lines = [f"• {cat}: {_money(amt)}" for cat, amt in list(snap.by_category.items())[:8]]
                reply = ChatReply(
                    answer=f"Spending breakdown for {snap.month}:\n" + "\n".join(lines),
                    insights=snap.insights[:3],
                )
            self._remember(text, reply.answer)
            return reply

        if m := re.search(r"show\s+([a-zA-Z &]+)\s+transactions?", lower):
            category = m.group(1).strip().title()
            start, end = month_bounds(date.today())
            txs = self.ledger.list_transactions(start=start, end=end, category=category, limit=12)
            if not txs:
                reply = ChatReply(answer=f"No {category} transactions this month.")
            else:
                lines = [
                    f"• {t.booked_on.isoformat()}  {t.merchant:<22} {_money(t.amount)}"
                    for t in txs
                ]
                reply = ChatReply(answer=f"Recent {category} transactions:\n" + "\n".join(lines))
            self._remember(text, reply.answer)
            return reply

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
            reply = ChatReply(answer=answer, insights=snap.insights)
            self._remember(text, reply.answer)
            return reply

        # Open-ended coaching: optional LLM first, then offline AI planner.
        llm_answer = llm_coach(self.ledger, text)
        if llm_answer:
            reply = ChatReply(answer=llm_answer, insights=summarize_month(self.ledger).insights[:3])
            self._remember(text, reply.answer)
            return reply

        answer, insights = narrative_coach(self.ledger, text)
        reply = ChatReply(answer=answer, insights=insights)
        self._remember(text, reply.answer)
        return reply

    def _remember(self, user: str, assistant: str) -> None:
        self.history.append((user, assistant))
        if len(self.history) > 12:
            self.history = self.history[-12:]
