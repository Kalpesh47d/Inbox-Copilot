"""Streamlit UI. Run with:  streamlit run app.py"""
import streamlit as st

import db
from triage_run import run_triage

PRIORITY_COLOR = {5: "#d93025", 4: "#f29900", 3: "#1a73e8", 2: "#80868b", 1: "#bdc1c6"}

st.set_page_config(page_title="Inbox Copilot", page_icon="📬", layout="wide")
st.title("📬 Inbox Copilot")
db.init_db()

if st.button("Fetch & triage new emails", type="primary"):
    bar = st.progress(0.0, text="Starting...")
    try:
        saved, failed = run_triage(
            lambda i, total, subject: bar.progress(i / total, text=f"{i}/{total}: {subject[:60]}"))
        bar.empty()
        if saved:
            st.success(f"Triaged {saved} new email(s).")
        if failed:
            st.warning(f"{failed} email(s) failed. Check the VS Code terminal for the reason.")
        if not saved and not failed:
            st.info("No new emails since last run.")
    except Exception as error:
        bar.empty()
        st.error(str(error))

emails = db.get_emails()
if not emails:
    st.info("No emails yet. Click the button above.")
    st.stop()

# Filters
col1, col2 = st.columns(2)
min_priority = col1.slider("Minimum priority", 1, 5, 3)
categories = sorted({e["category"] for e in emails})
chosen = col2.multiselect("Categories", categories, default=categories)

shown = [e for e in emails if e["priority"] >= min_priority and e["category"] in chosen]
st.caption(f"Showing {len(shown)} of {len(emails)} emails")

for e in shown:
    color = PRIORITY_COLOR[e["priority"]]
    with st.container(border=True):
        left, right = st.columns([6, 1])
        left.markdown(
            f"<span style='background:{color};color:white;padding:2px 8px;border-radius:6px'>"
            f"P{e['priority']}</span> &nbsp; **{e['subject']}**  \n"
            f"<small>{e['sender']} · {e['category']}</small>",
            unsafe_allow_html=True,
        )
        left.write(e["summary"])
        left.caption(f"Why: {e['reason']}")

        # Feedback: was the priority right? Saved for Phase 4 (learning your priorities).
        if e["vote"] is None:
            up, down = right.columns(2)
            if up.button("👍", key=f"up-{e['id']}", help="Priority is right"):
                db.save_feedback(e["id"], 1)
                st.rerun()
            if down.button("👎", key=f"down-{e['id']}", help="Priority is wrong"):
                db.save_feedback(e["id"], -1)
                st.rerun()
        else:
            right.write("👍 saved" if e["vote"] > 0 else "👎 saved")
