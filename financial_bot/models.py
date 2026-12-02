from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class Transaction(BaseModel):
    id: Optional[int] = None
    booked_on: date
    merchant: str
    amount: float  # negative = outflow, positive = inflow
    category: str = "Uncategorized"
    account: str = "Checking"
    notes: str = ""
    is_recurring: bool = False


class Budget(BaseModel):
    category: str
    monthly_limit: float = Field(gt=0)


class Insight(BaseModel):
    kind: Literal["info", "warning", "success"]
    title: str
    detail: str


class ChatReply(BaseModel):
    answer: str
    insights: list[Insight] = Field(default_factory=list)


class Snapshot(BaseModel):
    generated_at: datetime
    month: str
    income: float
    spending: float
    net: float
    by_category: dict[str, float]
    subscriptions: list[dict]
    budgets: list[dict]
    insights: list[Insight]
