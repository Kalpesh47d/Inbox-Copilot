"""Fetch new inbox emails, triage each one, extract actions, save to SQLite.

Step 1 (triage):  every new email  -> priority, category, summary
Step 2 (actions): important emails -> meetings, deadlines, tasks (saved as 'pending')
Nothing is created in Google Calendar here; that only happens when you click Approve.
"""
import time
from typing import Callable

import db
from agents.actions import extract_actions
from agents.triage import triage_email
from config import FETCH_COUNT
from gmail_client import get_service, list_inbox, read_body
from llm import check_ollama

Progress = Callable[[int, int, str], None]


def run_triage(progress: Progress = lambda i, n, s: None) -> tuple[int, int, int]:
    """Returns (emails saved, emails failed, actions found)."""
    check_ollama()
    db.init_db()
    service = get_service()
    new_emails = [e for e in list_inbox(service, FETCH_COUNT) if not db.is_triaged(e["id"])]

    # Step 1: triage
    saved, failed = 0, 0
    bodies: dict[str, str] = {}  # reuse bodies in step 2 instead of downloading twice
    for i, email in enumerate(new_emails, 1):
        progress(i, len(new_emails), f"Triage: {email['subject']}")
        body = read_body(service, email["id"])
        bodies[email["id"]] = body
        result = triage_email(email["sender"], email["subject"], email["date"], body)
        if result is None:  # model failed twice: not saved, it will be retried next run
            print(f"[triage] FAILED: {email['subject'][:60]}")
            failed += 1
            continue
        db.save_email(email, result)
        saved += 1

    # Step 2: actions (also covers important emails triaged in earlier runs)
    todo = db.emails_needing_actions()
    found = 0
    for i, email in enumerate(todo, 1):
        progress(i, len(todo), f"Actions: {email['subject']}")
        body = bodies.get(email["id"]) or read_body(service, email["id"])
        actions = extract_actions(email["sender"], email["subject"], email["date"], body)
        found += db.save_actions(email["id"], actions)
    return saved, failed, found


if __name__ == "__main__":
    start = time.time()
    saved, failed, found = run_triage(lambda i, n, s: print(f"[{i}/{n}] {s[:75]}"))
    print(f"\nSaved {saved}, failed {failed}, actions found {found}, "
          f"in {time.time() - start:.0f}s\n")
    for e in db.get_emails()[:10]:
        print(f"P{e['priority']} [{e['category']}] {e['subject'][:60]}\n    {e['summary']}\n")
    pending = db.get_actions("pending")
    if pending:
        print("Pending actions (approve them in the app):")
        for a in pending:
            when = f"{a['date']} {a['time']}".strip() or "no date"
            print(f"  - [{a['type']}] {a['title']}  ({when})")
