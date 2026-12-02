# financial-bot (Cinch)

Chat-first **AI money coach** for spending, budgets, subscriptions, and “can I afford this?” questions — a local-first take inspired by products like **Cleo**, **Monarch Money**, **Copilot Money**, and ChatGPT Finances.

![Cinch dashboard](docs/screenshots/dashboard.png)

## What it does

- Conversational money Q&A over your local ledger
- Month summary, category mix, and budget pace
- Subscription / recurring bill spotting
- “Can I afford this?” checks by category
- Weekly spending recap

No bank login required for the demo: it ships with a realistic sample ledger in SQLite. Optional OpenAI key unlocks free-form LLM answers grounded in that ledger. The coach **never moves money**.

## Stack

- **Python 3.9+** · SQLite ledger
- **Typer + Rich** CLI chat
- **FastAPI** JSON API
- **Streamlit + Plotly** dashboard
- Offline AI planner (cuts, anomalies, savings projections) + optional OpenAI grounding

## Quick start

```bash
git clone https://github.com/nj7782/financial-bot.git
cd financial-bot
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -e .

financial-bot seed
financial-bot summary
financial-bot chat
```

One-shot questions:

```bash
financial-bot ask "how's my month"
financial-bot ask "subscriptions"
financial-bot ask "can I afford $40 dining"
financial-bot ask "set budget Dining 200"
```

### Dashboard

```bash
streamlit run financial_bot/app.py
```

### API

```bash
uvicorn financial_bot.api:app --reload
# GET  /summary
# POST /chat  {"message":"weekly recap"}
```

### Optional LLM

```bash
export OPENAI_API_KEY=sk-...
# optional: OPENAI_MODEL=gpt-4.1-mini
financial-bot ask "what should I cut this month?"
```

Offline AI still answers planning questions without a key:

```bash
financial-bot ask "how can I save \$100"
financial-bot ask "any unusual spending?"
financial-bot ask "help me plan an emergency fund"
```

## Tests

```bash
pip install -r requirements.txt -e .
pytest -q
```

## Screenshots

![Spend mix](docs/screenshots/spend_mix.png)

![CLI chat](docs/screenshots/cli_chat.png)

Demo clip of the coach answering live questions: [`docs/demo_session.txt`](docs/demo_session.txt)

## Project layout

```text
financial_bot/
  cli.py          # seed / summary / chat / ask
  coach.py        # intent router + AI planner + optional LLM
  ai.py           # anomalies, cut plans, savings projections
  insights.py     # budgets, subscriptions, recap, afford
  db.py           # SQLite ledger
  api.py          # FastAPI
  app.py          # Streamlit UI
tests/
data/
  sample_transactions.csv
docs/screenshots/
```

## Notes

- Informational only — not financial, tax, or investment advice.
- Sample merchants/amounts are synthetic.
- Point `--csv` / `--db` at your own exports when you’re ready; keep credentials out of git.

## License

MIT-style use for your own projects; respect upstream package licenses.
