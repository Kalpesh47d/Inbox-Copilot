"""Google Calendar only (free). Only called after the user clicks Approve.

- meeting with a time  -> timed event, popup 30 min before
- anything with a date -> all-day event, popup the day before (deadlines get "⏰ Due:")
- no date              -> not sent to Google; kept as a to-do inside the app
"""
import hashlib
import re
from datetime import date, datetime, timedelta
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from google_auth import get_credentials

TZ = "Asia/Kolkata"
TITLE_PREFIX = {"deadline": "⏰ Due: ", "reply_needed": "↩️ Reply: "}


def uses_calendar(action: dict) -> bool:
    """Anything with a date goes to Google Calendar."""
    return bool(action.get("date"))


def event_body(action: dict) -> dict:
    """Build a Calendar event. With a time: timed event. Without: all-day event."""
    description = f"{action.get('details', '')}\n\nFrom email: {action.get('email_subject', '')}".strip()
    title = TITLE_PREFIX.get(action.get("type", ""), "") + action["title"]
    body: dict[str, Any] = {"summary": title, "description": description}
    if action.get("time"):
        start = datetime.fromisoformat(f"{action['date']}T{action['time']}")
        end = start + timedelta(minutes=int(action.get("duration_minutes") or 60))
        body["start"] = {"dateTime": start.isoformat(), "timeZone": TZ}
        body["end"] = {"dateTime": end.isoformat(), "timeZone": TZ}
        reminder_minutes = 30
    else:
        day = date.fromisoformat(action["date"])
        body["start"] = {"date": day.isoformat()}
        body["end"] = {"date": (day + timedelta(days=1)).isoformat()}  # end date is exclusive
        reminder_minutes = 24 * 60  # all-day: remind the day before
    body["reminders"] = {"useDefault": False,
                         "overrides": [{"method": "popup", "minutes": reminder_minutes}]}
    return body


def event_id_for(title: str, day: str) -> str:
    """Same title + same day = same id, even from a duplicate email. Google rejects a second insert
    with the same id (409), so one real-world event can never become two."""
    key = re.sub(r"\W+", " ", title.lower()).strip()
    return "ic" + hashlib.sha1(f"{key}|{day}".encode()).hexdigest()  # hex = valid Google id


def execute(action: dict, event_id: str | None = None, restore: bool = False) -> str:
    """Create the Calendar event and return its link. No date -> keep as an in-app to-do.

    Safe to repeat: the id is derived from title + date, so a retry or a duplicate email can't make a
    second event. If you deleted the event yourself, it stays deleted unless restore=True (a manual Approve).
    """
    if not uses_calendar(action):
        return "Saved as a to-do in Inbox Copilot (no date, so not added to Calendar)"
    body = event_body(action)
    event_id = event_id or event_id_for(action["title"], action["date"])
    body["id"] = event_id
    calendar = build("calendar", "v3", credentials=get_credentials())
    try:
        event = calendar.events().insert(calendarId="primary", body=body).execute()
    except HttpError as error:
        if int(error.resp.status) != 409:
            raise
        existing = calendar.events().get(calendarId="primary", eventId=event_id).execute()
        if existing.get("status") != "cancelled":
            return existing.get("htmlLink", "Calendar event already existed (not duplicated)")
        if not restore:
            return "You deleted this event earlier, so it was not added again"
        body["status"] = "confirmed"
        event = calendar.events().update(calendarId="primary", eventId=event_id, body=body).execute()
    return event.get("htmlLink", "Calendar event created")
