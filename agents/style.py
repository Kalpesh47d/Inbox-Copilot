"""Style agent: learns how YOU write from a few of your sent emails (done once, then cached)."""
import json

from pydantic import BaseModel, Field

import db
from llm import call_llm

SETTING_KEY = "style_profile"


class StyleProfile(BaseModel):
    greeting: str = Field("Hi", description="how the user usually opens, e.g. 'Hi', 'Hello sir'")
    sign_off: str = Field("Thanks", description="how the user usually closes, e.g. 'Regards'")
    tone: str = Field("polite and simple", description="2-5 words, e.g. 'friendly, informal'")
    length: str = Field("short", description="short / medium / long")
    notes: str = Field("", description="other habits: language mix, emojis, punctuation")


DEFAULT = StyleProfile()

SYSTEM = """You study how ONE person writes emails. You get several emails they SENT.
Describe their style as JSON:
{"greeting": "...", "sign_off": "...", "tone": "...", "length": "...", "notes": "..."}
Describe only what you see. Do not copy private details (names, numbers, addresses)."""


def learn_style(sent_bodies: list[str]) -> StyleProfile:
    """Build a style profile from sent emails and save it in the database."""
    if not sent_bodies:
        profile = DEFAULT
    else:
        samples = "\n\n---\n\n".join(f"<sent_email>\n{b}\n</sent_email>" for b in sent_bodies)
        profile = call_llm(SYSTEM, samples, StyleProfile, max_tokens=300) or DEFAULT
    db.set_setting(SETTING_KEY, profile.model_dump_json())
    return profile


def get_style() -> StyleProfile | None:
    """The saved profile, or None if we haven't learned it yet."""
    raw = db.get_setting(SETTING_KEY)
    return StyleProfile(**json.loads(raw)) if raw else None
