"""Check the dates the action agent produced against the email text. Done in code, not by the model.

A 4B model gets calendar arithmetic wrong ("this Friday" -> a Sunday) and sometimes invents a
date when the email gives none. A wrong calendar event is worse than none, so every date must be
backed by the email: written out ("23 Dec", "12/23", "2026-12-23") or a word code can resolve
("tomorrow", "Friday"). Otherwise it is corrected (when the email names exactly one date) or cleared.
"""
import re
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime

_MONTH_NAMES = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
MONTHS = {m: i for i, m in enumerate(_MONTH_NAMES, 1)}
WEEKDAYS = {n: i for i, n in enumerate(
    ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"])}

_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\b", re.I)
_MONTH_DAY = re.compile(rf"\b{_MONTH}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I)
_NUMERIC = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?\b")
_ISO = re.compile(r"\b\d{4}-(\d{2})-(\d{2})\b")


def reference_date(email_date: str, today: date) -> date:
    """Words like 'tomorrow' are relative to when the email was SENT; fall back to today."""
    try:
        return parsedate_to_datetime(email_date).date()
    except (TypeError, ValueError):
        return today


def explicit_dates(text: str) -> set[tuple[int, int]]:
    """(month, day) pairs written out in the text."""
    found: set[tuple[int, int]] = set()
    for day, month in _DAY_MONTH.findall(text):
        found.add((MONTHS[month[:3].lower()], int(day)))
    for month, day in _MONTH_DAY.findall(text):
        found.add((MONTHS[month[:3].lower()], int(day)))
    for a, b, _ in _NUMERIC.findall(text):
        for month, day in ((int(b), int(a)), (int(a), int(b))):  # 23/12 (India) or 12/23 (US)
            if 1 <= month <= 12 and 1 <= day <= 31:
                found.add((month, day))
    for month, day in _ISO.findall(text):
        found.add((int(month), int(day)))
    return found


def relative_dates(text: str, ref: date) -> list[set[date]]:
    """One set of candidate dates per relative word found ('Friday' -> this Friday or next)."""
    lower, found = text.lower(), []
    if re.search(r"\bday after tomorrow\b", lower):
        found.append({ref + timedelta(days=2)})
    elif re.search(r"\btomorrow\b", lower):
        found.append({ref + timedelta(days=1)})
    if re.search(r"\b(today|tonight)\b", lower):
        found.append({ref})
    for name, weekday in WEEKDAYS.items():
        if re.search(rf"\b{name}\b", lower):
            upcoming = ref + timedelta(days=(weekday - ref.weekday()) % 7)
            found.append({upcoming, upcoming + timedelta(days=7)})  # "next Friday" can mean either
    return found


def _next_occurrence(month: int, day: int, ref: date) -> date | None:
    for year in (ref.year, ref.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            return None
        if candidate >= ref - timedelta(days=1):
            return candidate
    return None


def verify_action_dates(actions: list, subject: str, body: str, email_date: str, today: date) -> None:
    """Fix or clear any action date the email does not support. Changes the actions in place."""
    text = f"{subject}\n{body}"
    ref = reference_date(email_date, today)
    explicit = explicit_dates(text)
    relative = relative_dates(text, ref)
    supported_relative = set().union(*relative) if relative else set()
    for a in actions:
        if not a.date:
            continue
        try:
            day = date.fromisoformat(a.date)
        except ValueError:
            a.date = ""
            continue
        if (day.month, day.day) in explicit or day in supported_relative:
            continue                                   # the email backs this date
        if len(explicit) == 1 and not relative:        # the email names exactly one date: use it
            fixed = _next_occurrence(*next(iter(explicit)), ref)
        elif not explicit and len(relative) == 1:      # exactly one 'Friday' / 'tomorrow': resolve it
            fixed = min(relative[0])
        else:
            fixed = None
        if fixed:
            a.details = f"{a.details} (date corrected from {a.date})".strip()
            a.date = fixed.isoformat()
        else:                                          # better no date than a wrong one
            a.details = f"{a.details} (date {a.date} not found in the email, removed)".strip()
            a.date = ""


_CLOCK_AMPM = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?![a-z])", re.I)
_CLOCK_24 = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")


def times_in(text: str) -> set[str]:
    """Clock times written in the text, as 'HH:MM' (24 h). '11 AM' -> 11:00, '5:30 pm' -> 17:30."""
    found = set()
    for hour, minute, ampm in _CLOCK_AMPM.findall(text):
        h = int(hour) % 12 + (12 if ampm[0].lower() == "p" else 0)
        if int(hour) <= 12:
            found.add(f"{h:02d}:{minute or '00'}")
    for hour, minute in _CLOCK_24.findall(_CLOCK_AMPM.sub(" ", text)):  # not the '5:30' inside '5:30 pm'
        found.add(f"{int(hour):02d}:{minute}")
    return found


def verify_action_times(actions: list, subject: str, body: str) -> None:
    """Clear any time the email does not contain. No time = an all-day event, which is never wrong."""
    mentioned = times_in(f"{subject}\n{body}")
    for a in actions:
        if a.time and a.time not in mentioned:
            a.details = f"{a.details} (time {a.time} not found in the email, removed)".strip()
            a.time = ""
