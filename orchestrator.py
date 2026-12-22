"""Autopilot: for each new email, a manager agent decides which agents run, and they talk to each other.

    triage ──▶ manager picks ──▶ actions ──▶ manager picks ──▶ reply ◀──▶ reviewer ──▶ finish
                    │                 └─ "facts" message ──────────▶ reply
                    └─ finish                     reviewer ── "fix this" message ──▶ reply

Rules that keep it safe with a small model:
  * The LLM only CHOOSES among steps that code says are legal (agents/router.py).
  * Code, not the LLM, decides what touches Gmail/Calendar (apply_policies below).
  * It never sends email. Replies go to Gmail Drafts, and only after the reviewer approved them.
  * Every failure has a defined outcome: retry, skip, degrade to a human, or stop the whole run.

Run:  python orchestrator.py --dry-run     (decide and print, change nothing)
      python orchestrator.py               (the real thing)
"""
import argparse
import os
import re
import sys
import time
import traceback
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import calendar_client
import db
from agents.actions import TZ, extract_actions
from agents.errors import AgentFailed, FatalError, classify_error
from agents.reply import draft_reply
from agents.reviewer import review_draft
from agents.router import default_next, legal_next, route
from agents.state import AgentMessage, EmailState, Step
from agents.triage import Triage, triage_email
from config import (AUTOPILOT_FETCH_COUNT, AUTOPILOT_MAX_AGE_DAYS, LOCK_STALE_MINUTES, AUTO_CALENDAR, AUTO_CALENDAR_MIN_CONF, AUTO_CALENDAR_MIN_PRIORITY, AUTO_DRAFTS, CIRCUIT_BREAKER,
                    EMAIL_TIME_BUDGET_S, MAX_DRAFTS_PER_RUN, MAX_STEPS, USER_NAME)
from gmail_client import create_draft, get_service, list_inbox, read_body
from llm import check_ollama
from replies import ensure_style

LOG_PATH = Path(__file__).resolve().parent / "autopilot.log"
LOCK_PATH = Path(__file__).resolve().parent / "autopilot.lock"
SLEEP = time.sleep  # tests replace this so retries don't really wait
RETRY_WAITS = (2, 5)  # seconds before 2nd and 3rd try of a transient failure


@dataclass
class Ctx:
    """Things that live for one whole run (not one email)."""
    service: object = None
    dry_run: bool = False
    transient_streak: int = 0   # circuit breaker: consecutive transient failures across emails
    drafts_made: int = 0


# --------------------------------------------------------------------------- running one agent

def run_step(state: EmailState, ctx: Ctx, agent: str, fn: Callable,
             detail: Callable = lambda result: "ok"):
    """Run one agent safely. Returns its result, or None if it failed.

    transient error -> wait and retry (up to 3 tries); too many in a row -> FatalError (stop the run)
    permanent error -> give up on this agent only; the rest of the email carries on
    fatal error     -> FatalError (stop the run)
    """
    start, last_error = time.time(), ""
    for attempt in range(1, len(RETRY_WAITS) + 2):
        try:
            result = fn()
            if result is None:
                raise AgentFailed("the model returned no valid answer")
            ctx.transient_streak = 0
            _log(state, ctx, agent, True, start, detail(result))
            return result
        except Exception as error:  # noqa: BLE001 - one bad agent must not kill the email
            last_error = f"{type(error).__name__}: {error}"[:250]
            kind = classify_error(error)
            if kind == "fatal":
                raise FatalError(f"{agent}: {last_error}") from error
            if kind == "transient":
                ctx.transient_streak += 1
                if ctx.transient_streak >= CIRCUIT_BREAKER:
                    raise FatalError(f"{CIRCUIT_BREAKER} failures in a row ({last_error}). "
                                     "Is Ollama running and the internet up?") from error
                if attempt <= len(RETRY_WAITS):
                    SLEEP(RETRY_WAITS[attempt - 1])
                    continue
            break  # permanent, or out of retries
    state.failed.add(agent)
    state.notes.append(f"{agent} failed: {last_error}")
    _log(state, ctx, agent, False, start, last_error)
    return None


def _log(state: EmailState, ctx: Ctx, agent: str, ok: bool, start: float, detail: str) -> None:
    step = Step(len(state.steps) + 1, agent, ok, time.time() - start, detail)
    state.steps.append(step)
    print(f"  [{step.n}] {agent:<9} {'ok ' if ok else 'FAIL'} {step.seconds:4.1f}s  {detail[:90]}")
    if not ctx.dry_run:
        db.log_agent_run(state.email["id"], step.n, agent, ok, step.seconds, detail)


# --------------------------------------------------------------------------- the agents (one function each)

def _body(state: EmailState, ctx: Ctx) -> str:
    if not state.body:
        state.body = read_body(ctx.service, state.email["id"])
    return state.body


def _send(state: EmailState, ctx: Ctx, sender: str, to: str, kind: str, content: str) -> None:
    """One agent talks to another. Kept on the shared state AND written to the trace, so it is visible."""
    state.messages.append(AgentMessage(sender, to, kind, content))
    _log(state, ctx, "msg", True, time.time(), f"{sender} -> {to} ({kind}): {content}")


def _facts(state: EmailState) -> str:
    """What the actions agent told the reply agent (an agent-to-agent message)."""
    context = [m.content for m in state.messages if m.to == "reply" and m.kind == "context"]
    return context[-1] if context else ""


def _do_triage(state: EmailState, ctx: Ctx):
    e = state.email
    result = triage_email(e["sender"], e["subject"], e["date"], _body(state, ctx))
    if result:
        state.triage = result
        if not ctx.dry_run:
            db.save_email(e, result)
    return result


def _do_actions(state: EmailState, ctx: Ctx):
    e = state.email
    found = extract_actions(e["sender"], e["subject"], e["date"], _body(state, ctx), strict=True)
    state.actions = found
    if not ctx.dry_run:
        db.save_actions(e["id"], found)
    if found:  # tell the reply agent what was found, so a reply can confirm it
        lines = "; ".join(f"{a.type} '{a.title}' {a.date} {a.time}".strip() for a in found)
        _send(state, ctx, "actions", "reply", "context", f"Facts found in the email: {lines}.")
    return found  # [] means "ran fine, found nothing"; only None counts as a failure


def _do_reply(state: EmailState, ctx: Ctx):
    e = state.email
    parts = []
    if _facts(state):
        parts.append(f"{_facts(state)} You may confirm these.")
    feedback = [m.content for m in state.messages if m.to == "reply" and m.kind == "feedback"]
    if feedback:
        parts.append(f"A reviewer rejected your previous draft. Fix this: {feedback[-1]}")
    text = draft_reply(ensure_style(ctx.service), e["sender"], e["subject"], _body(state, ctx),
                       " ".join(parts))
    if text:
        state.draft, state.review = text, None
        state.rounds += 1
    return text


def _do_review(state: EmailState, ctx: Ctx):
    e = state.email
    review = review_draft(e["sender"], e["subject"], _body(state, ctx), state.draft, _facts(state),
                          known_names=USER_NAME)
    if review:
        state.review = review
        if not review.approved:  # agent-to-agent: the reviewer talks back to the writer
            _send(state, ctx, "reviewer", "reply", "feedback", review.feedback)
    return review


AGENTS = {"triage": _do_triage, "actions": _do_actions, "reply": _do_reply, "review": _do_review}


def _describe(agent: str, state: EmailState) -> Callable:
    def detail(result) -> str:
        if agent == "triage":
            return f"P{state.triage.priority} {state.triage.category}"
        if agent == "actions":
            return f"{len(state.actions)} action(s)"
        if agent == "reply":
            return f"draft #{state.rounds} ({len(state.draft)} chars)"
        return "approved" if state.review.approved else f"rejected: {state.review.feedback}"
    return detail


# --------------------------------------------------------------------------- the loop for one email

def _decide(state: EmailState, ctx: Ctx, options: list[str]) -> tuple[str, str]:
    if len(options) == 1:
        return options[0], "only one legal step"
    if "router" in state.failed:
        return default_next(options), "router unavailable, using default"
    def ask_manager():
        _body(state, ctx)  # the routing rule looks at the email text
        return route(state, options)

    out = run_step(state, ctx, "router", ask_manager, detail=lambda r: f"-> {r[0]} ({r[1]})")
    return out if out else (default_next(options), "router failed, using default")


def hydrate(state: EmailState) -> None:
    """Pick up where an earlier run stopped: reuse triage/actions/reply already stored."""
    row = db.get_email(state.email["id"])
    if row:
        state.triage = Triage(priority=row["priority"], category=row["category"],
                              summary=row["summary"], reason=row["reason"])
        if row.get("actions_checked"):
            state.actions = []
    state.has_reply = db.get_reply(state.email["id"]) is not None


def process_email(state: EmailState, ctx: Ctx) -> None:
    hydrate(state)
    deadline = time.time() + EMAIL_TIME_BUDGET_S
    for _ in range(MAX_STEPS):
        if time.time() > deadline:
            state.notes.append("time budget for this email ran out")
            return
        options = legal_next(state)
        choice, why = _decide(state, ctx, options)
        if choice == "finish":
            return
        sequence = [choice]
        if choice == "reply" and "actions" in options:
            # Agent-to-agent request: the reply agent needs the dates before it writes anything.
            _send(state, ctx, "reply", "actions", "request", "I need meeting/deadline facts before replying.")
            sequence = ["actions", "reply"]
        for agent in sequence:
            if run_step(state, ctx, agent, lambda a=agent: AGENTS[a](state, ctx),
                        detail=_describe(agent, state)) is None:
                break
    state.notes.append(f"stopped after {MAX_STEPS} steps")


# --------------------------------------------------------------------------- side effects (code decides, not the LLM)

_event_id = calendar_client.event_id_for  # same title + same day = same id (see calendar_client)


def _calendar_ok(a: dict) -> bool:
    """Only confident, dated meetings and deadlines in the near future go to Calendar by themselves."""
    if a["type"] not in ("meeting", "deadline") or a["confidence"] < AUTO_CALENDAR_MIN_CONF:
        return False
    try:
        day = datetime.strptime(a["date"], "%Y-%m-%d").date()
    except ValueError:
        return False
    today = datetime.now(TZ).date()
    return today <= day <= today + timedelta(days=365)


def _pending(state: EmailState, ctx: Ctx) -> list[dict]:
    if ctx.dry_run:
        return [{**a.model_dump(), "id": None, "email_subject": state.email["subject"]}
                for a in state.actions or []]
    return [a for a in db.get_actions("pending") if a["email_id"] == state.email["id"]]


def apply_policies(state: EmailState, ctx: Ctx) -> None:
    eid, t = state.email["id"], state.triage
    if t is None or t.category in db.ACTION_CATEGORIES_SKIPPED:
        return  # scams and promos never cause side effects

    if AUTO_CALENDAR and t.priority >= AUTO_CALENDAR_MIN_PRIORITY:  # low-priority mail waits for you
        for a in filter(_calendar_ok, _pending(state, ctx)):
            if ctx.dry_run:
                state.notes.append(f"would add to Calendar: {a['title']} on {a['date']}")
                continue
            link = run_step(state, ctx, "calendar",
                            lambda a=a: calendar_client.execute(a, _event_id(a["title"], a["date"])),
                            detail=lambda r: str(r)[:80])
            if link:
                db.update_action(a["id"], status="done", result=link)
            else:  # shows up in the History tab with a Retry button
                db.update_action(a["id"], status="failed", result=state.notes[-1][:500])

    if state.draft is None:
        return
    approved = bool(state.review and state.review.approved)
    if ctx.dry_run:
        state.notes.append(f"would {'save to Gmail Drafts' if approved else 'keep for you to check'}:\n"
                           f"{state.draft}")  # full text, so you can judge the draft in a dry run
        return
    db.save_reply(eid, state.draft, status="draft")  # always keep a copy in the app
    if approved and AUTO_DRAFTS and ctx.drafts_made < MAX_DRAFTS_PER_RUN:
        draft_id = run_step(state, ctx, "gmail_draft",
                            lambda: create_draft(ctx.service, eid, state.draft),
                            detail=lambda r: "saved to Gmail Drafts")
        if draft_id:
            db.save_reply(eid, state.draft, status="saved", gmail_draft_id=draft_id)
            state.draft_in_gmail = True
            ctx.drafts_made += 1


def outcome(state: EmailState, dry_run: bool = False) -> tuple[str, str]:
    """(status, note). done = finished by itself, retry = try again next run, needs_human = look at it.

    In a dry run nothing is saved to Gmail, so an approved draft counts as 'would be saved'."""
    note = "; ".join(state.notes)
    if state.failed & {"orchestrator", "triage", "actions"}:
        return "retry", note
    if state.draft is None and "reply" in state.failed:
        return "retry", note
    saved = state.draft_in_gmail or (dry_run and bool(state.review and state.review.approved))
    if state.draft is not None and not saved:
        why = ("reviewer rejected every draft" if state.review and not state.review.approved
               else "draft not reviewed or not saved")
        return "needs_human", f"{why}. {note}".strip()
    return "done", note


# --------------------------------------------------------------------------- the run

class AlreadyRunning(RuntimeError):
    """Another autopilot run holds the lock. Not an error when scheduled: the next run will catch up."""


@contextmanager
def single_instance(path: Path = None):
    """Only one real run at a time: two runs at once would both draft a reply to the same email."""
    path = path or LOCK_PATH
    if path.exists() and time.time() - path.stat().st_mtime < LOCK_STALE_MINUTES * 60:
        raise AlreadyRunning("Another autopilot run is in progress (autopilot.lock). "
                           f"If that is wrong, delete the file or wait {LOCK_STALE_MINUTES} minutes.")
    path.write_text(str(os.getpid()))
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def recent_new_emails(service) -> list[dict]:
    """New emails from the last few days that autopilot has not handled yet."""
    oldest_ms = (time.time() - AUTOPILOT_MAX_AGE_DAYS * 86400) * 1000
    return [e for e in list_inbox(service, AUTOPILOT_FETCH_COUNT, db.handled_ids())
            if e["timestamp"] >= oldest_ms and db.job_should_run(e["id"])]


def run_autopilot(progress: Callable[[int, int, str], None] = lambda i, n, s: None,
                  dry_run: bool = False) -> dict:
    check_ollama()
    db.init_db()
    if dry_run:  # a dry run changes nothing, so it needs no lock
        return _run(progress, dry_run)
    with single_instance():
        return _run(progress, dry_run)


def _run(progress, dry_run: bool) -> dict:
    ctx = Ctx(service=get_service(), dry_run=dry_run)
    todo = recent_new_emails(ctx.service)
    stats: Counter = Counter()
    stopped = ""
    for i, email in enumerate(todo, 1):
        progress(i, len(todo), email["subject"])
        print(f"\n[{i}/{len(todo)}] {email['subject'][:70]}")
        state = EmailState(email=email)
        try:
            process_email(state, ctx)
            apply_policies(state, ctx)
        except FatalError as error:  # a dependency is down: stop, leave the rest for the next run
            stopped = str(error)
            break
        except Exception as error:  # noqa: BLE001 - a bug or poison email must not kill the run
            state.failed.add("orchestrator")
            state.notes.append(f"unexpected {type(error).__name__}: {error}")
        status, note = outcome(state, dry_run)
        for line in state.notes:
            print(f"      note: {line}".replace("\n", "\n          | "))  # multi-line notes (drafts)
        if not dry_run:
            status = db.record_job(email["id"], status, note)
        print(f"  => {status}{' (dry run: nothing was changed)' if dry_run else ''}")
        stats[status] += 1
    return {"processed": sum(stats.values()), "left": len(todo) - sum(stats.values()),
            "stopped": stopped, **stats}


def main() -> int:
    parser = argparse.ArgumentParser(description="Inbox Copilot autopilot")
    parser.add_argument("--dry-run", action="store_true",
                        help="decide and print only: no database, Gmail or Calendar changes")
    parser.add_argument("--unattended", action="store_true",
                        help="for the scheduler: write to autopilot.log, never open a browser")
    args = parser.parse_args()
    if args.unattended:
        os.environ["AUTOPILOT_NONINTERACTIVE"] = "1"
        sys.stdout = sys.stderr = open(LOG_PATH, "a", buffering=1, encoding="utf-8")  # pythonw has no console
    print(f"\n=== autopilot {datetime.now():%Y-%m-%d %H:%M:%S}{' (dry run)' if args.dry_run else ''} ===")
    try:
        summary = run_autopilot(dry_run=args.dry_run)
    except AlreadyRunning as error:
        print(f"skipped: {error}")
        return 0
    except Exception as error:  # noqa: BLE001 - always leave a readable line in the log
        print(f"AUTOPILOT FAILED: {type(error).__name__}: {error}")
        if not isinstance(error, FatalError):
            traceback.print_exc()
        return 1
    print("Summary:", summary)
    if summary["stopped"]:
        print(f"RUN STOPPED EARLY: {summary['stopped']}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
