from __future__ import annotations

import csv
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Iterator, Optional

from financial_bot.models import Budget, Transaction
from financial_bot.paths import DEFAULT_DB, SAMPLE_CSV, ensure_data_dir


SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booked_on TEXT NOT NULL,
    merchant TEXT NOT NULL,
    amount REAL NOT NULL,
    category TEXT NOT NULL,
    account TEXT NOT NULL DEFAULT 'Checking',
    notes TEXT NOT NULL DEFAULT '',
    is_recurring INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS budgets (
    category TEXT PRIMARY KEY,
    monthly_limit REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class Ledger:
    def __init__(self, db_path: Path | None = None) -> None:
        ensure_data_dir()
        self.db_path = Path(db_path or DEFAULT_DB)
        self._init_db()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    def reset(self) -> None:
        if self.db_path.exists():
            self.db_path.unlink()
        self._init_db()

    def count_transactions(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM transactions").fetchone()
            return int(row["n"])

    def add_transaction(self, tx: Transaction) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO transactions
                (booked_on, merchant, amount, category, account, notes, is_recurring)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tx.booked_on.isoformat(),
                    tx.merchant,
                    tx.amount,
                    tx.category,
                    tx.account,
                    tx.notes,
                    1 if tx.is_recurring else 0,
                ),
            )
            return int(cur.lastrowid)

    def add_many(self, txs: Iterable[Transaction]) -> int:
        n = 0
        for tx in txs:
            self.add_transaction(tx)
            n += 1
        return n

    def list_transactions(
        self,
        *,
        start: date | None = None,
        end: date | None = None,
        category: str | None = None,
        limit: int = 200,
    ) -> list[Transaction]:
        clauses: list[str] = []
        params: list[object] = []
        if start:
            clauses.append("booked_on >= ?")
            params.append(start.isoformat())
        if end:
            clauses.append("booked_on <= ?")
            params.append(end.isoformat())
        if category:
            clauses.append("LOWER(category) = LOWER(?)")
            params.append(category)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        sql = f"""
            SELECT * FROM transactions
            {where}
            ORDER BY booked_on DESC, id DESC
            LIMIT ?
        """
        with self.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_tx(r) for r in rows]

    def set_budget(self, category: str, monthly_limit: float) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO budgets(category, monthly_limit) VALUES(?, ?)
                ON CONFLICT(category) DO UPDATE SET monthly_limit=excluded.monthly_limit
                """,
                (category, monthly_limit),
            )

    def list_budgets(self) -> list[Budget]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT category, monthly_limit FROM budgets ORDER BY category"
            ).fetchall()
        return [Budget(category=r["category"], monthly_limit=float(r["monthly_limit"])) for r in rows]

    def seed_from_csv(self, csv_path: Path | None = None, *, reset: bool = True) -> int:
        path = Path(csv_path or SAMPLE_CSV)
        if not path.exists():
            raise FileNotFoundError(f"Sample CSV not found: {path}")
        if reset:
            self.reset()
        txs: list[Transaction] = []
        with path.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                txs.append(
                    Transaction(
                        booked_on=date.fromisoformat(row["date"]),
                        merchant=row["merchant"].strip(),
                        amount=float(row["amount"]),
                        category=row.get("category", "Uncategorized").strip() or "Uncategorized",
                        account=row.get("account", "Checking").strip() or "Checking",
                        notes=row.get("notes", "").strip(),
                        is_recurring=row.get("is_recurring", "").strip().lower() in {"1", "true", "yes"},
                    )
                )
        return self.add_many(txs)

    def seed_defaults(self) -> None:
        defaults = [
            ("Groceries", 450),
            ("Dining", 250),
            ("Transport", 180),
            ("Shopping", 200),
            ("Subscriptions", 80),
            ("Entertainment", 120),
        ]
        for category, limit in defaults:
            self.set_budget(category, limit)

    @staticmethod
    def _row_to_tx(row: sqlite3.Row) -> Transaction:
        return Transaction(
            id=int(row["id"]),
            booked_on=date.fromisoformat(row["booked_on"]),
            merchant=row["merchant"],
            amount=float(row["amount"]),
            category=row["category"],
            account=row["account"],
            notes=row["notes"] or "",
            is_recurring=bool(row["is_recurring"]),
        )


def month_bounds(day: Optional[date] = None) -> tuple[date, date]:
    day = day or date.today()
    start = day.replace(day=1)
    if start.month == 12:
        end = date(start.year + 1, 1, 1)
    else:
        end = date(start.year, start.month + 1, 1)
    # inclusive end = day before next month
    from datetime import timedelta

    return start, end - timedelta(days=1)


def parse_month(value: str | None) -> date:
    if not value:
        return date.today().replace(day=1)
    return datetime.strptime(value, "%Y-%m").date().replace(day=1)
