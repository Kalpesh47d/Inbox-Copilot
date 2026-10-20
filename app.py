"""Streamlit UI. Run with:  streamlit run app.py"""
from datetime import date, datetime

import streamlit as st

import calendar_client
import db
from triage_run import run_triage

PRIORITY_COLOR = {5: "#d93025", 4: "#f29900", 3: "#1a73e8", 2: "#80868b", 1: "#bdc1c6"}
TYPE_ICON = {"meeting": "📅", "deadline": "⏰", "task": "✅", "reply_needed": "↩️"}

st.set_page_config(page_title="Inbox Copilot", page_icon="📬", layout="wide")
st.title("📬 Inbox Copilot")
db.init_db()

if st.button("Fetch & triage new emails", type="primary"):
    bar = st.progress(0.0, text="Starting...")
    try:
        saved, failed, found = run_triage(
            lambda i, total, label: bar.progress(i / total, text=f"{i}/{total} · {label[:60]}"))
        bar.empty()
        if saved or found:
            st.success(f"Triaged {saved} new email(s), found {found} new action(s).")
        if failed:
            st.warning(f"{failed} email(s) failed. Check the VS Code terminal for the reason.")
        if not saved and not failed and not found:
            st.info("No new emails since last run.")
    except Exception as error:
        bar.empty()
        st.error(str(error))

pending = db.get_actions("pending")
inbox_tab, actions_tab, history_tab = st.tabs(
    ["📥 Inbox", f"⚡ Pending actions ({len(pending)})", "🗂️ History"])


# ---------------------------------------------------------------- Inbox
with inbox_tab:
    emails = db.get_emails()
    if not emails:
        st.info("No emails yet. Click the button above.")
    else:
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

                # Feedback: was the priority right? Used in Phase 4 (learning your priorities).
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


# ---------------------------------------------------------------- Pending actions
def _parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


with actions_tab:
    if not pending:
        st.info("No pending actions. Important emails with meetings or deadlines will show up here.")
    st.caption("Nothing is added to your Google Calendar until you click Approve. "
               "Actions without a date stay here as to-dos.")

    for a in pending:
        aid = a["id"]
        with st.container(border=True):
            st.markdown(f"{TYPE_ICON.get(a['type'], '•')} **{a['type'].replace('_', ' ').title()}**"
                        f" · from *{a['email_subject']}*  "
                        f"<small>(confidence {a['confidence']:.0%})</small>",
                        unsafe_allow_html=True)
            if a["details"]:
                st.caption(a["details"])

            # Editable fields: fix anything the model got wrong before approving.
            c1, c2, c3 = st.columns([4, 2, 1])
            title = c1.text_input("Title", a["title"], key=f"title-{aid}")
            picked = c2.date_input("Date", _parse_date(a["date"]), key=f"date-{aid}",
                                   format="DD/MM/YYYY")
            time_text = c3.text_input("Time (HH:MM)", a["time"], key=f"time-{aid}")

            target = "Google Calendar" if picked else "my to-do list (pick a date to use Calendar)"
            b1, b2, _ = st.columns([1, 1, 4])
            if b1.button(f"Approve → {target}", key=f"ok-{aid}", type="primary"):
                time_clean = time_text.strip()
                if time_clean:
                    try:
                        time_clean = datetime.strptime(time_clean, "%H:%M").strftime("%H:%M")
                    except ValueError:
                        st.error("Time must look like 14:30")
                        st.stop()
                fields = {"title": title.strip(), "date": picked.isoformat() if picked else "",
                          "time": time_clean}
                db.update_action(aid, **fields)
                try:
                    result = calendar_client.execute({**a, **fields})
                    db.update_action(aid, status="done", result=result)
                    st.toast(f"Done: {fields['title']}")
                except Exception as error:
                    db.update_action(aid, status="failed", result=str(error)[:500])
                    st.error(f"Could not create it: {error}")
                    st.stop()
                st.rerun()
            if b2.button("Reject", key=f"no-{aid}"):
                db.update_action(aid, status="rejected")
                st.rerun()


# ---------------------------------------------------------------- History
with history_tab:
    done = [a for a in db.get_actions() if a["status"] != "pending"]
    if not done:
        st.info("Approved and rejected actions will appear here.")
    for a in done:
        icon = {"done": "✅", "rejected": "🚫", "failed": "⚠️"}.get(a["status"], "•")
        when = f"{a['date']} {a['time']}".strip() or "no date"
        line = f"{icon} **{a['title']}** · {when} · {a['status']}"
        if a["status"] == "done" and (a["result"] or "").startswith("http"):
            line += f" · [open in Calendar]({a['result']})"
        st.markdown(line)
        if a["status"] == "failed":
            st.caption(a["result"])
            if st.button("Retry", key=f"retry-{a['id']}"):
                db.update_action(a["id"], status="pending", result="")
                st.rerun()
