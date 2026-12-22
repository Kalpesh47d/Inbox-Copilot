"""Streamlit UI. Run with:  streamlit run app.py"""
from datetime import date, datetime

import streamlit as st

import calendar_client
import db
import orchestrator
import replies
from agents.style import get_style
from gmail_client import is_no_reply
from triage_run import run_triage

PRIORITY_COLOR = {5: "#d93025", 4: "#f29900", 3: "#1a73e8", 2: "#80868b", 1: "#bdc1c6"}
TYPE_ICON = {"meeting": "📅", "deadline": "⏰", "task": "✅", "reply_needed": "↩️"}

st.set_page_config(page_title="Inbox Copilot", page_icon="📬", layout="wide")
st.title("📬 Inbox Copilot")
db.init_db()

# ---------------------------------------------------------------- Sidebar: your style
with st.sidebar:
    st.subheader("✍️ Your writing style")
    style = get_style()
    if style:
        st.caption(f"**Greeting:** {style.greeting}  \n**Sign-off:** {style.sign_off}  \n"
                   f"**Tone:** {style.tone}  \n**Length:** {style.length}")
        if style.notes:
            st.caption(f"**Habits:** {style.notes}")
    else:
        st.caption("Not learned yet. It is learned from your sent emails the first time "
                   "you draft a reply.")
    if st.button("Learn from my sent emails"):
        with st.spinner("Reading your sent emails..."):
            try:
                replies.relearn_style()
                st.rerun()
            except Exception as error:
                st.error(str(error))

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

# ---------------------------------------------------------------- Autopilot (manager agent)
auto_col, dry_col, _ = st.columns([2, 2, 4])
dry = dry_col.checkbox("Dry run (change nothing)", value=True,
                       help="Shows what the agents would do. Untick it to let them save drafts and calendar events.")
if auto_col.button("🤖 Run autopilot"):
    bar = st.progress(0.0, text="Starting...")
    try:
        summary = orchestrator.run_autopilot(
            lambda i, total, label: bar.progress(i / total, text=f"{i}/{total} · {label[:60]}"),
            dry_run=dry)
        bar.empty()
        if summary["stopped"]:
            st.error(f"Stopped early: {summary['stopped']}")
        st.success(f"Handled {summary['processed']} email(s): {summary.get('done', 0)} done, "
                   f"{summary.get('needs_human', 0)} need you, {summary.get('retry', 0)} will retry."
                   + (" (dry run: nothing was changed)" if dry else ""))
    except Exception as error:
        bar.empty()
        st.error(str(error))

pending = db.get_actions("pending")
open_drafts = db.get_replies("draft")
needs_human = db.get_jobs("needs_human")
inbox_tab, actions_tab, replies_tab, history_tab, labels_tab, agents_tab = st.tabs(
    ["📥 Inbox", f"⚡ Pending actions ({len(pending)})", f"✍️ Replies ({len(open_drafts)})",
     "🗂️ History", "🧪 Labels & accuracy", f"🤖 Agent log ({len(needs_human)} need you)"])


def reply_editor(email_id: str, key: str) -> None:
    """Edit a draft, ask the AI to change it, save it to Gmail drafts, or discard it."""
    reply = db.get_reply(email_id)
    if not reply or reply["status"] == "discarded":
        return
    if reply["status"] == "saved":
        st.success(f"Saved in Gmail drafts. [Open drafts]({replies.GMAIL_DRAFTS_URL})")
        return
    text = st.text_area("Your reply (edit freely)", reply["body"], height=200,
                        key=f"{key}-text-{email_id}")
    change = st.text_input("Ask the AI to change it (optional)",
                           placeholder="e.g. make it shorter, say I'm free on Friday",
                           key=f"{key}-chg-{email_id}")
    b1, b2, b3, _ = st.columns([2, 1, 1, 3])
    if b1.button("💾 Save to Gmail drafts", key=f"{key}-save-{email_id}", type="primary"):
        try:
            replies.save_to_gmail(email_id, text)
            st.toast("Saved to Gmail drafts. Nothing was sent.")
            st.rerun()
        except Exception as error:
            st.error(f"Could not save the draft: {error}")
    if b2.button("🔁 Rewrite", key=f"{key}-redo-{email_id}"):
        with st.spinner("Rewriting..."):
            try:
                replies.make_draft(email_id, change)
                st.session_state.pop(f"{key}-text-{email_id}", None)  # show the new text
                st.rerun()
            except Exception as error:
                st.error(str(error))
    if b3.button("Discard", key=f"{key}-del-{email_id}"):
        db.save_reply(email_id, text, status="discarded")
        st.rerun()


# ---------------------------------------------------------------- Inbox
with inbox_tab:
    emails = db.get_emails()
    if not emails:
        st.info("No emails yet. Click the button above.")
    else:
        col1, col2, col3 = st.columns([2, 3, 2])
        min_priority = col1.slider("Minimum priority", 1, 5, 1)
        categories = sorted({e["category"] for e in emails})
        chosen = col2.multiselect("Categories", categories, default=categories)
        order = col3.radio("Sort by", ["Newest first", "Priority"], horizontal=True)
        shown = [e for e in emails if e["priority"] >= min_priority and e["category"] in chosen]
        if order == "Newest first":
            shown.sort(key=lambda e: e["timestamp"], reverse=True)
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

                reply = db.get_reply(e["id"])
                if is_no_reply(e["sender"]):
                    pass  # automated sender: replying would go nowhere
                elif reply is None or reply["status"] == "discarded":
                    if left.button("✍️ Draft reply", key=f"draft-{e['id']}"):
                        with st.spinner("Writing a reply in your style..."):
                            try:
                                replies.make_draft(e["id"])
                                st.rerun()
                            except Exception as error:
                                st.error(str(error))
                else:
                    with left:
                        reply_editor(e["id"], "inbox")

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
                    result = calendar_client.execute({**a, **fields}, restore=True)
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


# ---------------------------------------------------------------- Replies
with replies_tab:
    st.caption("Replies are only saved as Gmail DRAFTS. Inbox Copilot never sends email.")
    all_replies = [r for r in db.get_replies() if r["status"] != "discarded"]
    if not all_replies:
        st.info("No drafts yet. Click ✍️ Draft reply on an email in the Inbox tab.")
    for r in all_replies:
        with st.container(border=True):
            st.markdown(f"**{r['subject']}**  \n<small>to {r['sender']}</small>",
                        unsafe_allow_html=True)
            reply_editor(r["email_id"], "replies")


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


# ---------------------------------------------------------------- Labels & accuracy (Phase 6)
with labels_tab:
    from pathlib import Path

    CATEGORIES = ["personal", "work", "finance", "updates", "promo", "suspicious"]
    emails = sorted(db.get_emails(), key=lambda e: e["timestamp"], reverse=True)
    labeled = {e["id"] for e in db.get_labeled_emails()}
    st.markdown(f"**{len(labeled)} of {len(emails)} emails labeled.** "
                "Set the priority and category *you* think is right. 👍 in the Inbox also counts "
                "as a label. Aim for 30+ labels, then run the evaluation.")
    st.progress(len(labeled) / len(emails) if emails else 0.0)
    only_unlabeled = st.toggle("Show only unlabeled", value=True)

    for e in emails:
        if only_unlabeled and e["id"] in labeled:
            continue
        label = db.get_label(e["id"])
        with st.container(border=True):
            st.markdown(f"**{e['subject']}**  \n<small>{e['sender']} · model said "
                        f"**P{e['priority']} {e['category']}**</small>", unsafe_allow_html=True)
            st.caption(e["summary"])
            c1, c2, c3 = st.columns([2, 2, 1])
            pr = c1.selectbox("Correct priority", [5, 4, 3, 2, 1],
                              index=[5, 4, 3, 2, 1].index(label["priority"] if label else e["priority"]),
                              key=f"lp-{e['id']}")
            current_cat = label["category"] if label else e["category"]
            cat = c2.selectbox("Correct category", CATEGORIES,
                               index=CATEGORIES.index(current_cat) if current_cat in CATEGORIES else 0,
                               key=f"lc-{e['id']}")
            if c3.button("Save label", key=f"ls-{e['id']}"):
                db.save_label(e["id"], pr, cat)
                st.rerun()

    st.divider()
    st.subheader("Latest evaluation report")
    st.code("python -m eval.run_eval --set both", language="powershell")
    report = Path("eval/report.md")
    if report.exists():
        st.markdown(report.read_text(encoding="utf-8"), unsafe_allow_html=True)
    else:
        st.caption("No report yet. Run the command above in the VS Code terminal.")


# ---------------------------------------------------------------- Agent log (autopilot)
with agents_tab:
    if needs_human:
        st.subheader("Needs you")
        for j in needs_human:
            st.warning(f"**{j['subject'] or j['email_id']}**  \n{j['last_error']}")
    st.subheader("Recent agent steps")
    st.caption("Every step the manager and the agents took, newest first.")
    runs = db.get_agent_runs()
    if not runs:
        st.info("No autopilot runs yet.")
    for r in runs:
        icon = "✅" if r["ok"] else "❌"
        st.markdown(f"{icon} `{r['agent']}` · step {r['step']} · {r['seconds']}s · "
                    f"*{(r['subject'] or '')[:50]}*  \n<small>{r['detail']}</small>",
                    unsafe_allow_html=True)
