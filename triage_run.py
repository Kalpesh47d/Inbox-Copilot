"""Fetch new inbox emails, triage each one, and save to SQLite. Used by the CLI and the app."""
import time
from typing import Callable

import db
from agents.triage import triage_email
from config import FETCH_COUNT
from gmail_client import get_service, list_inbox, read_body
from llm import check_ollama


def run_triage(progress: Callable[[int, int, str], None] = lambda i, n, s: None) -> tuple[int, int]:
    """Triage emails not seen before. Returns (saved, failed) counts."""
    check_ollama()
    db.init_db()
    service = get_service()
    new_emails = [e for e in list_inbox(service, FETCH_COUNT) if not db.is_triaged(e["id"])]

    saved, failed = 0, 0
    for i, email in enumerate(new_emails, 1):
        progress(i, len(new_emails), email["subject"])
        body = read_body(service, email["id"])
        result = triage_email(email["sender"], email["subject"], email["date"], body)
        if result is None:  # model failed twice: not saved, it will be retried next run
            print(f"[triage] FAILED: {email['subject'][:60]}")
            failed += 1
            continue
        db.save_email(email, result)
        saved += 1
    return saved, failed


if __name__ == "__main__":
    start = time.time()
    saved, failed = run_triage(lambda i, n, s: print(f"[{i}/{n}] {s[:70]}"))
    print(f"\nSaved {saved}, failed {failed}, in {time.time() - start:.0f}s\n")
    for e in db.get_emails()[:10]:
        print(f"P{e['priority']} [{e['category']}] {e['subject'][:60]}\n    {e['summary']}\n")
