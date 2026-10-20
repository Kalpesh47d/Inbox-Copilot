"""Google Calendar only (free). Only called after the user clicks Approve.

- meeting with a time  -> timed event, popup 30 min before
- anything with a date -> all-day event, popup the day before (deadlines get "⏰ Due:")
- no date              -> not sent to Google; kept as a to-do inside the app
"""
from datetime import date, datetime, timedelta
from typing import Any

from googleapiclient.discovery import build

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


def execute(action: dict) -> str:
    """Create the Calendar event and return its link. No date -> keep as an in-app to-do."""
    if not uses_calendar(action):
        return "Saved as a to-do in Inbox Copilot (no date, so not added to Calendar)"
    calendar = build("calendar", "v3", credentials=get_credentials())
    event = calendar.events().insert(calendarId="primary", body=event_body(action)).execute()
    return event.get("htmlLink", "Calendar event created")
