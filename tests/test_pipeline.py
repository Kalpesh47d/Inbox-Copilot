"""Runs the full triage pipeline with fake Gmail + fake LLM. Run with:  pytest -q"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
import gmail_client  # noqa: E402
import llm  # noqa: E402
import triage_run  # noqa: E402


def test_pipeline(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))

    fake_inbox = [
        {"id": "1", "sender": "HR <hr@techcorp.com>", "subject": "Interview on 16 Oct",
         "date": "Mon", "snippet": "", "labels": ["INBOX"], "timestamp": 2},
        {"id": "2", "sender": "Swiggy <offers@swiggy.in>", "subject": "50% off",
         "date": "Mon", "snippet": "", "labels": ["INBOX"], "timestamp": 1},
    ]
    monkeypatch.setattr(triage_run, "get_service", lambda: None)
    monkeypatch.setattr(triage_run, "list_inbox", lambda s, n: fake_inbox)
    monkeypatch.setattr(triage_run, "read_body", lambda s, i: "body text")
    monkeypatch.setattr(triage_run, "check_ollama", lambda: None)
    monkeypatch.setattr(triage_run, "extract_actions", lambda *a: [])  # tested separately

    answers = iter([
        "not json",  # first attempt fails -> retry must kick in
        json.dumps({"priority": 5, "category": "work", "summary": "Interview 16 Oct 11 AM",
                    "reason": "interview needs confirmation"}),
        json.dumps({"priority": 1, "category": "promo", "summary": "Food discount",
                    "reason": "promotion"}),
    ])
    monkeypatch.setattr(llm._client, "chat", lambda **kw: NS(message=NS(content=next(answers))))

    assert triage_run.run_triage() == (2, 0, 0)
    rows = db.get_emails()
    assert [r["priority"] for r in rows] == [5, 1]  # sorted by priority

    db.save_feedback("1", 1)
    assert db.get_emails()[0]["vote"] == 1
    assert triage_run.run_triage() == (0, 0, 0)  # already triaged emails are skipped


def test_html_email_is_cleaned():
    raw = "<p>Hi,</p><p>Order&nbsp;#12 ships 20 Oct.</p> https://t.co/a https://t.co/b"
    text = gmail_client.clean_text(gmail_client.html_to_text(raw))
    assert "Order #12 ships 20 Oct." in text and "https" not in text


def test_messy_model_output_is_accepted(monkeypatch):
    """Think tags, code fences, wrong category names and string numbers get fixed, not rejected."""
    from agents.triage import triage_email
    messy = ('<think>hmm</think>```json\n{"priority": "4", "category": "Security", '
             '"summary": "New passkey added to OpenAI account.", "reason": "security change"}\n```')
    monkeypatch.setattr(llm._client, "chat", lambda **kw: NS(message=NS(content=messy)))
    result = triage_email("OpenAI", "Passkey added", "Mon", "body")
    assert result.priority == 4 and result.category == "updates"
