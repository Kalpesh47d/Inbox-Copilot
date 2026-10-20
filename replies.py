"""Phase 3 workflow: style -> draft -> (you edit) -> save as Gmail draft. Never sends."""
import db
from agents.reply import draft_reply
from agents.style import StyleProfile, get_style, learn_style
from gmail_client import create_draft, get_service, list_sent_bodies, read_body

GMAIL_DRAFTS_URL = "https://mail.google.com/mail/u/0/#drafts"


def ensure_style(service=None) -> StyleProfile:
    """Use the saved style; learn it from your sent mail the first time."""
    style = get_style()
    if style is None:
        style = learn_style(list_sent_bodies(service or get_service()))
    return style


def relearn_style() -> StyleProfile:
    return learn_style(list_sent_bodies(get_service()))


def make_draft(email_id: str, extra_instruction: str = "") -> str:
    """Write a reply for one email and keep it in the app (status 'draft')."""
    service = get_service()
    email = db.get_email(email_id)
    if email is None:
        raise RuntimeError("Email not found in the database.")
    style = ensure_style(service)
    body = read_body(service, email_id)
    text = draft_reply(style, email["sender"], email["subject"], body, extra_instruction)
    if not text:
        raise RuntimeError("The model could not write a reply. Check the terminal and try again.")
    db.save_reply(email_id, text, status="draft")
    return text


def save_to_gmail(email_id: str, text: str) -> str:
    """Save your (edited) reply into Gmail Drafts, in the same conversation."""
    draft_id = create_draft(get_service(), email_id, text)
    db.save_reply(email_id, text, status="saved", gmail_draft_id=draft_id)
    return draft_id
