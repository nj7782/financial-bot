from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from financial_bot.coach import MoneyCoach
from financial_bot.db import Ledger
from financial_bot.insights import summarize_month

st.set_page_config(page_title="Cinch — Money Coach", page_icon="💬", layout="wide")


@st.cache_resource
def get_ledger() -> Ledger:
    ledger = Ledger()
    if ledger.count_transactions() == 0:
        ledger.seed_from_csv(reset=True)
        ledger.seed_defaults()
    return ledger


ledger = get_ledger()
coach = MoneyCoach(ledger)
snap = summarize_month(ledger)

st.title("Cinch")
st.caption("Chat-first money coach · local ledger · inspired by Cleo, Monarch, and Copilot Money")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Income", f"${snap.income:,.0f}")
c2.metric("Spending", f"${snap.spending:,.0f}")
c3.metric("Net", f"${snap.net:,.0f}")
c4.metric("Subscriptions", str(len(snap.subscriptions)))

left, right = st.columns((1.2, 1))

with left:
    st.subheader("Ask Cinch")
    if "messages" not in st.session_state:
        st.session_state.messages = [
            {
                "role": "assistant",
                "content": "Hey — ask me how your month looks, what subscriptions you have, or if you can afford something.",
            }
        ]
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    prompt = st.chat_input("how's my month / subscriptions / can I afford $40 dining")
    if prompt:
        st.session_state.messages.append({"role": "user", "content": prompt})
        reply = coach.reply(prompt)
        st.session_state.messages.append({"role": "assistant", "content": reply.answer})
        st.rerun()

with right:
    st.subheader(f"Spend mix · {snap.month}")
    if snap.by_category:
        df = pd.DataFrame(
            {"category": list(snap.by_category.keys()), "amount": list(snap.by_category.values())}
        )
        fig = px.pie(
            df,
            names="category",
            values="amount",
            hole=0.45,
            color_discrete_sequence=[
                "#0F766E",
                "#146C80",
                "#1D4E89",
                "#B45309",
                "#BE123C",
                "#4338CA",
                "#15803D",
            ],
        )
        fig.update_layout(
            margin=dict(l=10, r=10, t=10, b=10),
            height=320,
            paper_bgcolor="rgba(0,0,0,0)",
            font_color="#0f172a",
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No spending yet.")

    st.subheader("Insights")
    for insight in snap.insights:
        st.write(f"**{insight.title}** — {insight.detail}")

    st.subheader("Budgets")
    if snap.budgets:
        bdf = pd.DataFrame(snap.budgets)
        st.dataframe(bdf, use_container_width=True, hide_index=True)
    else:
        st.caption("No budgets set.")
