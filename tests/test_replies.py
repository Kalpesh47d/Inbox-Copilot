"""Phase 3 tests: style learning, reply drafting, Gmail draft building. No internet."""
import base64
import email
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
import gmail_client  # noqa: E402
import llm  # noqa: E402
import replies  # noqa: E402
from agents.reply import draft_reply  # noqa: E402
from agents.style import StyleProfile, get_style  # noqa: E402
from agents.triage import Triage  # noqa: E402


def test_reply_is_threaded_and_prefixed():
    meta = {"thread_id": "t1", "to": "Ravi <ravi@x.com>", "subject": "Project update",
            "message_id": "<abc@x.com>", "references": "<old@x.com>"}
    raw = gmail_client.build_reply_raw(meta, "Hi Ravi,\nSounds good.\nThanks")
    msg = email.message_from_bytes(base64.urlsafe_b64decode(raw))
    assert msg["Subject"] == "Re: Project update"
    assert msg["To"] == "Ravi <ravi@x.com>"
    assert msg["In-Reply-To"] == "<abc@x.com>"
    assert msg["References"] == "<old@x.com> <abc@x.com>"
    # already "Re:" -> not doubled
    raw2 = gmail_client.build_reply_raw(dict(meta, subject="RE: Project update"), "ok")
    assert email.message_from_bytes(base64.urlsafe_b64decode(raw2))["Subject"] == "RE: Project update"


def test_no_reply_senders_are_detected():
    assert gmail_client.is_no_reply("Google <no-reply@accounts.google.com>")
    assert gmail_client.is_no_reply("noreply@tm.openai.com")
    assert not gmail_client.is_no_reply("Prof. Mehta <mehta@cdac.in>")


def test_style_with_braces_does_not_break_prompt(monkeypatch):
    seen = {}

    def fake_chat(**kw):
        seen["system"] = kw["messages"][0]["content"]
        return NS(message=NS(content=json.dumps({"body": "Hi sir,\n[your available time]\nRegards"})))

    monkeypatch.setattr(llm._client, "chat", fake_chat)
    style = StyleProfile(greeting="Hi sir", sign_off="Regards", notes="uses {curly} braces")
    text = draft_reply(style, "Prof", "Meeting?", "When are you free?")
    assert text.startswith("Hi sir") and "uses {curly} braces" in seen["system"]


def test_full_draft_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    mail = {"id": "e1", "sender": "Prof <p@cdac.in>", "subject": "Recommendation letter",
            "date": "Mon", "snippet": "", "timestamp": 1}
    db.save_email(mail, Triage(priority=4, category="personal", summary="s", reason="r"))

    monkeypatch.setattr(replies, "get_service", lambda: None)
    monkeypatch.setattr(replies, "read_body", lambda s, i: "Please send your resume by Friday.")
    monkeypatch.setattr(replies, "list_sent_bodies", lambda s: ["Hi sir, sure. Regards, Kalpesh"])
    answers = iter([
        json.dumps({"greeting": "Hi sir", "sign_off": "Regards", "tone": "polite",
                    "length": "short", "notes": ""}),                     # style
        json.dumps({"body": "Hi sir,\nI will send my resume by Friday.\nRegards"}),  # reply
    ])
    monkeypatch.setattr(llm._client, "chat", lambda **kw: NS(message=NS(content=next(answers))))

    text = replies.make_draft("e1")
    assert "resume" in text and get_style().greeting == "Hi sir"
    assert db.get_reply("e1")["status"] == "draft"

    monkeypatch.setattr(replies, "create_draft", lambda s, i, body: "draft-123")
    replies.save_to_gmail("e1", text + "\n(edited)")
    saved = db.get_reply("e1")
    assert saved["status"] == "saved" and saved["gmail_draft_id"] == "draft-123"
    assert saved["body"].endswith("(edited)")
