"""Phase 2 tests: action extraction, storage, and Calendar request bodies. No internet."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import calendar_client  # noqa: E402
import db  # noqa: E402
import llm  # noqa: E402
from agents.actions import Action, extract_actions  # noqa: E402
from agents.triage import Triage  # noqa: E402


def test_messy_action_fields_are_fixed():
    a = Action(type="Interview", title="Attend interview", date="16/10/2026", time="11:00 AM",
               duration_minutes="45", confidence="0.9")
    assert (a.type, a.date, a.time, a.duration_minutes, a.confidence) == \
        ("meeting", "2026-10-16", "11:00", 45, 0.9)
    bad = Action(type="???", title="x", date="sometime next week", time="soon")
    assert (bad.type, bad.date, bad.time) == ("task", "", "")


def test_low_confidence_and_duplicates_are_dropped(monkeypatch):
    answer = {"actions": [
        {"type": "meeting", "title": "Attend TechCorp interview", "date": "2026-10-16",
         "time": "11:00", "confidence": 0.95},
        {"type": "meeting", "title": "Attend TechCorp interview!", "date": "2026-10-16",
         "time": "11:00", "confidence": 0.9},          # duplicate
        {"type": "task", "title": "Maybe buy shoes", "confidence": 0.2},  # guess
    ]}
    monkeypatch.setattr(llm._client, "chat",
                        lambda **kw: NS(message=NS(content=json.dumps(answer))))
    actions = extract_actions("HR", "Interview", "Mon", "body")
    assert [a.title for a in actions] == ["Attend TechCorp interview"]


def test_actions_are_stored_once_and_old_emails_are_backfilled(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    email = {"id": "e1", "sender": "HR", "subject": "Interview", "date": "Mon",
             "snippet": "", "timestamp": 1}
    db.save_email(email, Triage(priority=5, category="work", summary="s", reason="r"))
    promo = dict(email, id="e2", subject="Sale")
    db.save_email(promo, Triage(priority=1, category="promo", summary="s", reason="r"))

    assert [e["id"] for e in db.emails_needing_actions()] == ["e1"]  # promo skipped
    act = Action(type="meeting", title="Attend interview", date="2026-10-16", time="11:00")
    assert db.save_actions("e1", [act, act]) == 1                     # duplicate ignored
    assert db.emails_needing_actions() == []                          # marked checked

    pending = db.get_actions("pending")
    assert pending[0]["email_subject"] == "Interview"
    db.update_action(pending[0]["id"], status="done", result="http://cal")
    assert db.get_actions("pending") == []


def test_calendar_and_task_bodies():
    meeting = {"type": "meeting", "title": "Interview", "date": "2026-10-16", "time": "11:00",
               "duration_minutes": 45, "details": "Google Meet", "email_subject": "Interview"}
    body = calendar_client.event_body(meeting)
    assert body["start"] == {"dateTime": "2026-10-16T11:00:00", "timeZone": "Asia/Kolkata"}
    assert body["end"]["dateTime"] == "2026-10-16T11:45:00"
    assert calendar_client.uses_calendar(meeting)

    all_day = calendar_client.event_body(dict(meeting, time=""))
    assert all_day["start"] == {"date": "2026-10-16"} and all_day["end"] == {"date": "2026-10-17"}

    deadline = {"type": "deadline", "title": "Pay card bill", "date": "2026-10-18", "time": ""}
    body = calendar_client.event_body(deadline)
    assert body["summary"] == "⏰ Due: Pay card bill"
    assert body["reminders"]["overrides"][0]["minutes"] == 1440   # day before
    assert calendar_client.uses_calendar(deadline)

    no_date = dict(deadline, date="")
    assert not calendar_client.uses_calendar(no_date)
    assert "to-do" in calendar_client.execute(no_date)            # no Google call needed
