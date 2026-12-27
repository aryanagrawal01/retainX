"""AI Business Copilot: grounded natural-language Q&A over already-computed
metrics (FR-COP, ARCHITECTURE.md section 16.3). Presentation only — this is
deliberately not a free-form LLM chat; every answer's numbers come from a
fixed set of metric resolvers, and an unrecognized question gets an honest
"cannot answer" rather than a guess.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import CopilotCannotAnswerError, RetainXError

st.set_page_config(page_title="RetainX — Copilot", page_icon="🤖", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("🤖 AI Business Copilot")
st.caption(
    "Ask a question about your business metrics. Answers are grounded in "
    "stored computations only — nothing is invented, and every answer cites "
    "its source."
)

with st.expander("Supported questions"):
    for q in facade.list_supported_copilot_questions(ctx):
        st.write(f"**{q.example}**")
        st.caption(q.description)

if "copilot_history" not in st.session_state:
    st.session_state.copilot_history = []

for entry in st.session_state.copilot_history:
    with st.chat_message(entry["role"]):
        st.write(entry["content"])

question = st.chat_input("Ask about revenue at risk, churn drivers, campaigns, health, CLV...")
if question:
    st.session_state.copilot_history.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.write(question)

    with st.chat_message("assistant"):
        try:
            answer = facade.ask_copilot(ctx, question)
            st.write(answer.answer)
            with st.expander("Sources"):
                for citation in answer.citations:
                    as_of = citation.as_of.strftime("%Y-%m-%d %H:%M") if citation.as_of else "n/a"
                    st.caption(f"{citation.metric} · as of {as_of}")
            st.session_state.copilot_history.append({"role": "assistant", "content": answer.answer})
        except CopilotCannotAnswerError as exc:
            message = f"I can't answer that from available data. I'd need: {exc.needed}."
            st.warning(message)
            st.session_state.copilot_history.append({"role": "assistant", "content": message})
        except RetainXError as exc:
            st.error(str(exc))
