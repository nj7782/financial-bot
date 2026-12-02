from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from financial_bot.coach import MoneyCoach
from financial_bot.db import Ledger
from financial_bot.insights import summarize_month
from financial_bot.models import ChatReply, Snapshot

app = FastAPI(
    title="Cinch Financial Bot",
    description="Local-first AI money coach API inspired by Cleo, Monarch, and Copilot Money.",
    version="1.0.0",
)


class AskBody(BaseModel):
    message: str = Field(min_length=1)


@app.on_event("startup")
def startup() -> None:
    ledger = Ledger()
    if ledger.count_transactions() == 0:
        ledger.seed_from_csv(reset=True)
        ledger.seed_defaults()


@app.get("/health")
def health() -> dict:
    return {"ok": True, "product": "cinch"}


@app.get("/summary", response_model=Snapshot)
def summary() -> Snapshot:
    return summarize_month(Ledger())


@app.post("/chat", response_model=ChatReply)
def chat(body: AskBody) -> ChatReply:
    return MoneyCoach(Ledger()).reply(body.message)


@app.post("/seed")
def seed() -> dict:
    ledger = Ledger()
    n = ledger.seed_from_csv(reset=True)
    ledger.seed_defaults()
    if n == 0:
        raise HTTPException(status_code=400, detail="No transactions loaded")
    return {"loaded": n}
