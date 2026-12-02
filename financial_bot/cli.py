from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from financial_bot.coach import MoneyCoach
from financial_bot.db import Ledger
from financial_bot.insights import summarize_month
from financial_bot.paths import SAMPLE_CSV

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Cinch — chat-first money coach")
console = Console()


def _ledger(db: Optional[Path]) -> Ledger:
    return Ledger(db)


@app.command("seed")
def seed(
    csv_path: Path = typer.Option(SAMPLE_CSV, "--csv", help="Transactions CSV"),
    db: Optional[Path] = typer.Option(None, "--db", help="SQLite path"),
) -> None:
    """Load sample (or custom) transactions and default budgets."""
    ledger = _ledger(db)
    n = ledger.seed_from_csv(csv_path, reset=True)
    ledger.seed_defaults()
    console.print(f"[green]Loaded {n} transactions[/green] into {ledger.db_path}")


@app.command("summary")
def summary(db: Optional[Path] = typer.Option(None, "--db")) -> None:
    """Show this month's cash-flow snapshot."""
    ledger = _ledger(db)
    if ledger.count_transactions() == 0:
        console.print("[yellow]No data yet. Run: financial-bot seed[/yellow]")
        raise typer.Exit(1)
    snap = summarize_month(ledger)
    table = Table(title=f"Month {snap.month}")
    table.add_column("Metric")
    table.add_column("Amount", justify="right")
    table.add_row("Income", f"${snap.income:,.2f}")
    table.add_row("Spending", f"${snap.spending:,.2f}")
    table.add_row("Net", f"${snap.net:,.2f}")
    console.print(table)

    cats = Table(title="Spending by category")
    cats.add_column("Category")
    cats.add_column("Spent", justify="right")
    for cat, amt in snap.by_category.items():
        cats.add_row(cat, f"${amt:,.2f}")
    console.print(cats)

    for insight in snap.insights:
        style = {"warning": "yellow", "success": "green", "info": "cyan"}[insight.kind]
        console.print(Panel(insight.detail, title=insight.title, border_style=style))


@app.command("chat")
def chat(db: Optional[Path] = typer.Option(None, "--db")) -> None:
    """Interactive money coach (Cleo-style)."""
    ledger = _ledger(db)
    if ledger.count_transactions() == 0:
        console.print("[yellow]No data yet. Run: financial-bot seed[/yellow]")
        raise typer.Exit(1)
    coach = MoneyCoach(ledger)
    console.print(
        Panel(
            "Cinch money coach — ask about spending, budgets, subscriptions, affordability.\n"
            "Type [bold]exit[/bold] to quit.",
            title="Chat",
            border_style="magenta",
        )
    )
    while True:
        try:
            message = console.input("[bold magenta]you>[/bold magenta] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print()
            break
        if not message:
            continue
        if message.lower() in {"exit", "quit", "q"}:
            break
        reply = coach.reply(message)
        console.print(Panel(reply.answer, title="cinch", border_style="green"))


@app.command("ask")
def ask(
    question: str = typer.Argument(..., help="Natural-language question"),
    db: Optional[Path] = typer.Option(None, "--db"),
) -> None:
    """One-shot question to the coach."""
    ledger = _ledger(db)
    if ledger.count_transactions() == 0:
        console.print("[yellow]No data yet. Run: financial-bot seed[/yellow]")
        raise typer.Exit(1)
    reply = MoneyCoach(ledger).reply(question)
    console.print(Panel(reply.answer, title="cinch", border_style="green"))


if __name__ == "__main__":
    app()
