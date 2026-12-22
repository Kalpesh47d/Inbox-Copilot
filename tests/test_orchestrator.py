"""Autopilot tests: fake LLM, fake Gmail, fake Calendar. Each test forces one situation. Run: pytest -q"""
import json
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import calendar_client  # noqa: E402
import db  # noqa: E402
import llm  # noqa: E402
import orchestrator  # noqa: E402
from agents.errors import FatalError, classify_error  # noqa: E402
from agents.actions import Action  # noqa: E402
from agents.dates import times_in, verify_action_dates, verify_action_times  # noqa: E402
from agents.reviewer import unsupported_numbers, unsupported_terms  # noqa: E402
from agents.router import asks_reader  # noqa: E402
from agents.style import StyleProfile  # noqa: E402

FUTURE = (date.today() + timedelta(days=10)).isoformat()  # inside the 365-day auto-calendar window
PERSON = {"id": "m1", "sender": "Rahul Sharma <rahul@gmail.com>", "subject": "Interview on 15 Jan",
          "date": "Mon", "snippet": "", "labels": ["INBOX"], "timestamp": int(time.time() * 1000)}
BODY = f"Hi, can you confirm the interview on {FUTURE} at 11:00? Regards, Rahul"

TRIAGE = json.dumps({"priority": 4, "category": "personal", "summary": "Interview confirmation asked",
                     "reason": "person asks a question"})
ACTIONS = json.dumps({"actions": [{"type": "meeting", "title": "Attend interview", "date": FUTURE,
                                   "time": "11:00", "confidence": 0.9, "details": "Rahul"}]})
ROUTE_REPLY = json.dumps({"next": "reply", "reason": "person asks something"})
GOOD_DRAFT = json.dumps({"body": f"Hi Rahul, yes I confirm the interview on {FUTURE} at 11:00. Thanks"})
BAD_DRAFT = json.dumps({"body": "Hi Rahul, I confirm and I can pay 9999 rupees. Thanks"})
APPROVE = json.dumps({"answers_every_question": True, "invents_facts": False, "tone_ok": True, "feedback": ""})
REJECT = json.dumps({"answers_every_question": False, "invents_facts": False, "tone_ok": True,
                     "feedback": "Be more specific."})


class FakeWorld:
    """Scripts the LLM per agent (found by a keyword in the system prompt) and records side effects."""
    KEYS = {"You triage ONE email": "triage", "list what the READER": "actions",
            "manager of an email": "router", "careful editor": "review", "reply email ON BEHALF": "reply"}

    def __init__(self, monkeypatch, tmp_path, **script):
        self.script = {k: list(v) for k, v in script.items()}
        self.calls, self.drafts, self.events = [], [], []
        monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
        db.init_db()
        monkeypatch.setattr(llm._client, "chat", self._chat)
        monkeypatch.setattr(orchestrator, "SLEEP", lambda s: None)
        monkeypatch.setattr(orchestrator, "LOCK_PATH", tmp_path / "autopilot.lock")
        # tests must not depend on the user's .env (which may turn autopilot features off)
        monkeypatch.setattr(orchestrator, "AUTO_CALENDAR", True)
        monkeypatch.setattr(orchestrator, "AUTO_DRAFTS", True)
        monkeypatch.setattr(orchestrator, "check_ollama", lambda: None)
        monkeypatch.setattr(orchestrator, "get_service", lambda: None)
        monkeypatch.setattr(orchestrator, "list_inbox", lambda s, n, skip=(): [PERSON])
        monkeypatch.setattr(orchestrator, "read_body", lambda s, i: BODY)
        monkeypatch.setattr(orchestrator, "ensure_style", lambda s: StyleProfile())
        monkeypatch.setattr(orchestrator, "create_draft", self._create_draft)
        monkeypatch.setattr(calendar_client, "execute", self._calendar)

    def _chat(self, **kw):
        agent = next(v for k, v in self.KEYS.items() if k in kw["messages"][0]["content"])
        self.calls.append(agent)
        answer = self.script[agent].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return NS(message=NS(content=answer))

    def _create_draft(self, service, email_id, text):
        outcome = self.script.get("gmail", [None]).pop(0) if self.script.get("gmail") else None
        if isinstance(outcome, Exception):
            raise outcome
        self.drafts.append(text)
        return "draft-1"

    def _calendar(self, action, event_id=None):
        self.events.append((action["title"], event_id))
        return "https://calendar.example/e1"


def run(dry_run=False):
    return orchestrator.run_autopilot(dry_run=dry_run)


def agents_run(world):
    return world.calls


# ------------------------------------------------------------------ the happy path and agent-to-agent talk

def test_manager_routes_and_agents_talk(monkeypatch, tmp_path):
    """reply asks actions for facts first; reviewer rejects, writer fixes; then it saves a Gmail draft."""
    w = FakeWorld(monkeypatch, tmp_path, triage=[TRIAGE], router=[ROUTE_REPLY], actions=[ACTIONS],
                  reply=[BAD_DRAFT, GOOD_DRAFT], review=[APPROVE, APPROVE])
    summary = run()
    # BAD_DRAFT mentions 9999 -> code rejects it even though the (fake) LLM approved it
    # the email asks something, so a code rule picks 'reply' (no LLM router call); actions runs first on request
    assert w.calls == ["triage", "actions", "reply", "review", "reply", "review"]
    assert summary["done"] == 1
    assert w.drafts == [json.loads(GOOD_DRAFT)["body"]]
    assert db.get_reply("m1")["status"] == "saved"
    assert w.events and w.events[0][1] == orchestrator._event_id("Attend interview", FUTURE)
    assert db.get_actions("done")[0]["title"] == "Attend interview"
    assert db.get_jobs("done")[0]["email_id"] == "m1"
    trace = [(r["agent"], r["detail"]) for r in reversed(db.get_agent_runs())]
    assert [a for a, _ in trace][:5] == ["triage", "router", "msg", "msg", "actions"]  # a message is logged as it is sent
    # the agents' conversation is in the trace: the request, then the facts, then the reviewer's correction
    talk = [d for a, d in trace if a == "msg"]
    assert talk[0].startswith("reply -> actions (request)")
    assert any(d.startswith("actions -> reply (context)") for d in talk)
    assert any(d.startswith("reviewer -> reply (feedback)") and "9999" in d for d in talk)


def test_scam_gets_no_actions_and_no_reply(monkeypatch, tmp_path):
    scam = json.dumps({"priority": 5, "category": "suspicious", "summary": "scam", "reason": "x"})
    w = FakeWorld(monkeypatch, tmp_path, triage=[scam])
    assert run()["done"] == 1
    assert w.calls == ["triage"]            # no router call, no actions, no reply
    assert not w.drafts and not w.events


def test_discarded_reply_is_never_redrafted(monkeypatch, tmp_path):
    w = FakeWorld(monkeypatch, tmp_path, triage=[TRIAGE], router=[json.dumps({"next": "finish"})],
                  actions=[ACTIONS])
    db.save_email(PERSON, orchestrator.Triage(priority=4, category="personal", summary="s", reason="r"))
    db.save_reply("m1", "old", status="discarded")
    run()
    assert "reply" not in w.calls


# ------------------------------------------------------------------ failure handling

def test_router_illegal_answer_falls_back_to_safe_default(monkeypatch, tmp_path):
    promo_ok = json.dumps({"priority": 3, "category": "finance", "summary": "bill", "reason": "x"})
    w = FakeWorld(monkeypatch, tmp_path, triage=[promo_ok],
                  router=[json.dumps({"next": "reply", "reason": "?"})],   # reply is not legal here
                  actions=[json.dumps({"actions": []})])
    run()
    assert w.calls == ["triage", "router", "actions"]   # fell back to the read-only default


def test_bad_triage_is_retried_then_parked_for_a_human(monkeypatch, tmp_path):
    w = FakeWorld(monkeypatch, tmp_path, triage=["not json"] * 6)
    for expected in ("retry", "retry", "needs_human"):
        run()
        assert db.get_jobs()[0]["status"] == expected
    assert db.job_should_run("m1") is False          # parked: no more wasted runs
    run()
    assert w.calls.count("triage") == 6              # 3 runs x (1 try + 1 internal retry)


def test_reviewer_rejecting_every_draft_leaves_it_for_the_human(monkeypatch, tmp_path):
    w = FakeWorld(monkeypatch, tmp_path, triage=[TRIAGE], router=[ROUTE_REPLY], actions=[ACTIONS],
                  reply=[GOOD_DRAFT] * 3, review=[REJECT] * 3)
    assert run()["needs_human"] == 1
    assert w.calls.count("reply") == 3               # 1 draft + 2 rewrites, then it stops
    assert not w.drafts                              # nothing reached Gmail
    assert db.get_reply("m1")["status"] == "draft"   # visible in the Replies tab
    assert "rejected" in db.get_jobs()[0]["last_error"]


def test_reviewer_down_means_no_gmail_draft(monkeypatch, tmp_path):
    w = FakeWorld(monkeypatch, tmp_path, triage=[TRIAGE], router=[ROUTE_REPLY], actions=[ACTIONS],
                  reply=[GOOD_DRAFT], review=["garbage", "garbage"])
    assert run()["needs_human"] == 1
    assert not w.drafts


def test_actions_model_failure_is_not_mistaken_for_no_actions(monkeypatch, tmp_path):
    FakeWorld(monkeypatch, tmp_path, triage=[TRIAGE], router=[ROUTE_REPLY],
              actions=["garbage", "garbage"], reply=[GOOD_DRAFT], review=[APPROVE])
    run()
    assert db.get_jobs()[0]["status"] == "retry"
    assert db.get_emails()[0]["actions_checked"] == 0   # so the next run really tries again


def test_transient_gmail_error_is_retried(monkeypatch, tmp_path):
    w = FakeWorld(monkeypatch, tmp_path, triage=[TRIAGE], router=[ROUTE_REPLY], actions=[ACTIONS],
                  reply=[GOOD_DRAFT], review=[APPROVE],
                  gmail=[ConnectionError("blip"), ConnectionError("blip")])
    assert run()["done"] == 1
    assert w.drafts                                   # third try worked


def test_circuit_breaker_stops_the_run_instead_of_hammering(monkeypatch, tmp_path):
    down = httpx.ConnectError("ollama is down")
    w = FakeWorld(monkeypatch, tmp_path, triage=[down] * 10)
    summary = run()
    assert "failures in a row" in summary["stopped"]
    assert summary["processed"] == 0 and summary["left"] == 1
    assert db.job_should_run("m1")                    # not blamed: it will be retried next run
    assert len(w.calls) == 3


def test_dry_run_changes_nothing(monkeypatch, tmp_path):
    w = FakeWorld(monkeypatch, tmp_path, triage=[TRIAGE], router=[ROUTE_REPLY], actions=[ACTIONS],
                  reply=[GOOD_DRAFT], review=[APPROVE])
    summary = run(dry_run=True)
    assert summary["done"] == 1                       # an approved draft counts as "would be saved"
    assert not w.drafts and not w.events
    assert db.get_emails() == [] and db.get_jobs() == [] and db.get_agent_runs() == []


def test_draft_cap_per_run(monkeypatch, tmp_path):
    w = FakeWorld(monkeypatch, tmp_path, triage=[TRIAGE], router=[ROUTE_REPLY], actions=[ACTIONS],
                  reply=[GOOD_DRAFT], review=[APPROVE])
    monkeypatch.setattr(orchestrator, "MAX_DRAFTS_PER_RUN", 0)
    assert run()["needs_human"] == 1 and not w.drafts   # kept in the app, not pushed to Gmail


def test_low_confidence_action_is_not_auto_added(monkeypatch, tmp_path):
    unsure = json.dumps({"actions": [{"type": "meeting", "title": "Maybe meet", "date": FUTURE,
                                      "confidence": 0.6}]})
    w = FakeWorld(monkeypatch, tmp_path, triage=[TRIAGE], router=[json.dumps({"next": "actions"})],
                  actions=[unsure])
    # after actions, the router is asked again (reply/finish)
    w.script["router"].append(json.dumps({"next": "finish"}))
    run()
    assert not w.events
    assert db.get_actions("pending")[0]["title"] == "Maybe meet"   # waits for you in the app


# ------------------------------------------------------------------ small pure functions

def test_unsupported_numbers():
    assert unsupported_numbers("see you 15 Jan at 11:00", "interview 15 Jan 2099 at 11:00") == []
    assert unsupported_numbers("I can pay 9999", "interview 15 Jan") == ["9999"]


def test_error_classification():
    from googleapiclient.errors import HttpError

    def http(status, body=b"{}"):
        return HttpError(NS(status=status, reason="x"), body)
    assert classify_error(http(503)) == "transient"
    assert classify_error(http(429)) == "transient"
    assert classify_error(http(404)) == "permanent"
    assert classify_error(http(401)) == "fatal"
    assert classify_error(http(403, b'{"error": "rateLimitExceeded"}')) == "transient"
    assert classify_error(http(403)) == "fatal"
    assert classify_error(httpx.ConnectError("x")) == "transient"
    assert classify_error(ValueError("x")) == "permanent"
    assert classify_error(FatalError("x")) == "fatal"


def test_duplicate_emails_make_the_same_calendar_event_id():
    a = orchestrator._event_id("Activate Google Workspace subscription", "2026-12-27")
    b = orchestrator._event_id("  activate google workspace SUBSCRIPTION! ", "2026-12-27")
    assert a == b and a.startswith("ic")
    assert a != orchestrator._event_id("Activate Google Workspace subscription", "2026-12-28")


def test_p3_email_never_auto_adds_to_calendar(monkeypatch, tmp_path):
    p3 = json.dumps({"priority": 3, "category": "updates", "summary": "pricing newsletter", "reason": "x"})
    w = FakeWorld(monkeypatch, tmp_path, triage=[p3], router=[json.dumps({"next": "actions"})],
                  actions=[ACTIONS])  # a confident (0.9), dated meeting...
    run()
    assert not w.events                                   # ...but P3, so it waits for you
    assert db.get_actions("pending")[0]["title"] == "Attend interview"


# ------------------------------------------------------------------ fix 1: dates are checked by code

SUN_20_DEC = "Sun, 20 Dec 2026 10:00:00 +0530"


def _act(day):
    return Action(type="deadline", title="x", date=day, confidence=0.9)


def test_weekday_is_resolved_by_code_not_the_model():
    a = _act("2026-12-27")  # the model said Sunday; the email says Friday
    verify_action_dates([a], "Submit the form by Friday", "due this Friday before 5 PM",
                        SUN_20_DEC, date(2026, 12, 20))
    assert a.date == "2026-12-25" and "corrected" in a.details


def test_date_the_email_never_mentions_is_removed():
    a = _act("2026-12-21")
    verify_action_dates([a], "Offer discussion", "which days are you free for a call this week?",
                        SUN_20_DEC, date(2026, 12, 20))
    assert a.date == ""            # becomes a to-do instead of a wrong calendar event


def test_supported_dates_are_kept():
    a, b = _act("2026-12-23"), _act("2026-12-21")
    verify_action_dates([a], "Interview", "Wednesday 23 December at 11:00", SUN_20_DEC, date(2026, 12, 20))
    verify_action_dates([b], "Call", "let's talk tomorrow", SUN_20_DEC, date(2026, 12, 20))
    assert (a.date, b.date) == ("2026-12-23", "2026-12-21")


def test_wrong_model_date_is_fixed_when_email_names_one_date():
    a = _act("2026-11-04")
    verify_action_dates([a], "Card bill", "payment due 5 Nov", "Tue, 20 Oct 2026 08:00:00 +0530",
                        date(2026, 12, 20))
    assert a.date == "2026-11-05"


# ------------------------------------------------------------------ fix 2: invented facts

def test_invented_name_in_draft_is_caught():
    email = "Which Ollama model did you finally pick, and does it run okay on a 4 GB GPU?"
    draft = "Hi,\n\nI used the Ollama 'mistral' model, which runs fine on a 4 GB GPU.\n\nRegards,\nKalpesh"
    assert unsupported_terms(draft, email) == ["mistral"]


def test_normal_draft_is_not_flagged():
    email = ("Hello, this is Priya from TechCorp HR. Interview Wednesday 23 December at 11:00 AM IST "
             "on Google Meet. Please confirm.")
    draft = ("Hi Priya,\n\nThank you for the invitation. I confirm the interview on Wednesday "
             "23 December at 11:00 AM IST on Google Meet.\n\nRegards,\nKalpesh")
    assert unsupported_terms(draft, email) == []


def test_reviewer_rejects_invented_model_even_if_llm_approves(monkeypatch, tmp_path):
    question = "Hi, which Ollama model did you pick and does it run on 4 GB? Thanks, Rohan"
    invented = json.dumps({"body": "Hi Rohan, I used the 'mistral' model and it runs on 4 GB. Thanks"})
    w = FakeWorld(monkeypatch, tmp_path, triage=[TRIAGE], router=[], actions=[json.dumps({"actions": []})],
                  reply=[invented] * 3, review=[APPROVE] * 3)
    monkeypatch.setattr(orchestrator, "read_body", lambda s, i: question)
    assert run()["needs_human"] == 1 and not w.drafts


# ------------------------------------------------------------------ fix 3: the manager replies to questions

def test_asks_reader_rule():
    assert asks_reader("Which model did you pick?")
    assert asks_reader("Please confirm that this time works")
    assert not asks_reader("Your order has been delivered.")
    assert asks_reader("We'd like to schedule it. Please\r\nconfirm that this time works.")  # hard-wrapped


def test_manager_replies_to_a_question_even_if_the_model_would_finish(monkeypatch, tmp_path):
    w = FakeWorld(monkeypatch, tmp_path, triage=[TRIAGE], router=[json.dumps({"next": "finish"})],
                  actions=[ACTIONS], reply=[GOOD_DRAFT], review=[APPROVE])
    run()
    assert "reply" in w.calls and w.script["router"]    # rule decided; the LLM was never asked


# ------------------------------------------------------------------ review fixes

def test_invented_time_is_removed_but_real_times_are_kept():
    real, fake = _act("2026-12-23"), _act("2026-12-23")
    real.time, fake.time = "11:00", "09:00"
    verify_action_times([real, fake], "Interview", "Wednesday at 11:00 AM IST, or call before 5 PM")
    assert (real.time, fake.time) == ("11:00", "") and "removed" in fake.details
    assert times_in("5:30 pm and 12 AM and 14:45") == {"17:30", "00:00", "14:45"}


def test_old_emails_are_ignored_and_a_second_run_is_blocked(monkeypatch, tmp_path):
    w = FakeWorld(monkeypatch, tmp_path, triage=[])
    day_ms = 86400 * 1000
    monkeypatch.setattr(orchestrator, "list_inbox", lambda s, n, skip=(): [dict(PERSON, timestamp=PERSON["timestamp"] - 9 * day_ms)])
    assert run()["processed"] == 0 and w.calls == []          # 9 days old: never drafted
    (tmp_path / "autopilot.lock").write_text("1234")           # another run is in progress
    with pytest.raises(RuntimeError, match="in progress"):
        run()
    assert (tmp_path / "autopilot.lock").exists()              # a blocked run must not remove it
    run(dry_run=True)                                          # a dry run needs no lock


def test_lock_is_released_after_a_run(monkeypatch, tmp_path):
    FakeWorld(monkeypatch, tmp_path, triage=[])
    monkeypatch.setattr(orchestrator, "list_inbox", lambda s, n, skip=(): [])
    run()
    assert not (tmp_path / "autopilot.lock").exists()


def _fake_calendar(monkeypatch, insert_error, existing=None):
    """A fake Google Calendar service. insert_error=None means the insert succeeds."""
    from googleapiclient.errors import HttpError
    calls = []

    class Req:
        def __init__(self, fn): self.fn = fn
        def execute(self): return self.fn()

    class Events:
        def insert(self, calendarId, body):
            calls.append("insert")
            def go():
                if insert_error:
                    raise HttpError(NS(status=409, reason="exists"), b"{}")
                return {"htmlLink": "https://cal/new"}
            return Req(go)
        def get(self, calendarId, eventId): return Req(lambda: existing)
        def update(self, calendarId, eventId, body):
            calls.append("update")
            return Req(lambda: {"htmlLink": "https://cal/restored"})

    monkeypatch.setattr(calendar_client, "build", lambda *a, **k: NS(events=lambda: Events()))
    monkeypatch.setattr(calendar_client, "get_credentials", lambda: None)
    return calls


ACTION = {"type": "meeting", "title": "Interview", "date": FUTURE, "time": "11:00", "email_subject": "x"}


def test_calendar_duplicate_returns_the_existing_event(monkeypatch):
    _fake_calendar(monkeypatch, True, existing={"status": "confirmed", "htmlLink": "https://cal/old"})
    assert calendar_client.execute(ACTION) == "https://cal/old"


def test_deleted_event_stays_deleted_for_autopilot_but_manual_approve_restores_it(monkeypatch):
    calls = _fake_calendar(monkeypatch, True, existing={"status": "cancelled"})
    assert "deleted this event earlier" in calendar_client.execute(ACTION)
    assert "update" not in calls
    assert calendar_client.execute(ACTION, restore=True) == "https://cal/restored"
    assert calendar_client.event_id_for("Interview!", "2026-12-23") == calendar_client.event_id_for("interview", "2026-12-23")


def test_unattended_run_never_opens_a_browser(monkeypatch, tmp_path):
    import google_auth
    monkeypatch.setattr(google_auth, "TOKEN_PATH", str(tmp_path / "missing.json"))
    monkeypatch.setenv("AUTOPILOT_NONINTERACTIVE", "1")
    with pytest.raises(FatalError, match="sign-in has expired"):
        google_auth.get_credentials()


def test_main_exit_codes(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sys, "argv", ["orchestrator.py", "--dry-run"])
    monkeypatch.setattr(orchestrator, "run_autopilot", lambda dry_run=False: {"processed": 0, "left": 0, "stopped": ""})
    assert orchestrator.main() == 0
    monkeypatch.setattr(orchestrator, "run_autopilot", lambda dry_run=False: {"processed": 1, "left": 4, "stopped": "ollama down"})
    assert orchestrator.main() == 2                       # the scheduler shows this run as failed
    def locked(dry_run=False):
        raise orchestrator.AlreadyRunning("busy")
    monkeypatch.setattr(orchestrator, "run_autopilot", locked)
    assert orchestrator.main() == 0                       # a busy lock is normal, not a failure


def test_handled_emails_are_not_downloaded_again(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    db.record_job("a", "done"); db.record_job("b", "retry"); db.record_job("c", "needs_human")
    assert db.handled_ids() == {"a", "c"}                 # 'b' is still waiting for a retry
