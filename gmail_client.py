"""Gmail access: sign in, list inbox emails, read one email as clean text. Read-only."""
import base64
import html
import os
import re
from typing import Any

from googleapiclient.discovery import build

from config import GMAIL_ADDRESS, MAX_BODY_CHARS
from google_auth import TOKEN_PATH, get_credentials


def get_service() -> Any:
    """Gmail API client using the shared Google sign-in (see google_auth.py)."""
    service = build("gmail", "v1", credentials=get_credentials())
    actual = service.users().getProfile(userId="me").execute().get("emailAddress", "")
    if GMAIL_ADDRESS and actual.casefold() != GMAIL_ADDRESS.casefold():
        os.remove(TOKEN_PATH)
        raise RuntimeError(f"Signed in as {actual}, but .env says {GMAIL_ADDRESS}. Run again.")
    return service


def _header(headers: list[dict], name: str) -> str:
    return next((h["value"] for h in headers if h["name"].lower() == name.lower()), "")


def list_inbox(service: Any, count: int, skip_ids: frozenset | set = frozenset()) -> list[dict[str, Any]]:
    """Newest inbox emails (metadata only). Uses the INBOX label: no search-index delay.

    skip_ids: emails already handled; their metadata is not downloaded."""
    resp = service.users().messages().list(userId="me", labelIds=["INBOX"],
                                           maxResults=count).execute()
    emails = []
    for m in resp.get("messages", []):
        if m["id"] in skip_ids:
            continue
        msg = service.users().messages().get(
            userId="me", id=m["id"], format="metadata",
            metadataHeaders=["From", "Subject", "Date"]).execute()
        headers = msg.get("payload", {}).get("headers", [])
        emails.append({
            "id": m["id"],
            "sender": _header(headers, "From"),
            "subject": _header(headers, "Subject"),
            "date": _header(headers, "Date"),
            "snippet": msg.get("snippet", ""),
            "labels": msg.get("labelIds", []),
            "timestamp": int(msg.get("internalDate", 0)),
        })
    return sorted(emails, key=lambda e: e["timestamp"], reverse=True)


# ---------- body extraction (handles HTML-only emails) ----------

def _decode(data: str) -> str:
    data += "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data).decode("utf-8", errors="ignore")


def _find_part(payload: dict, mime: str) -> str:
    data = payload.get("body", {}).get("data")
    if payload.get("mimeType") == mime and data:
        return _decode(data)
    for part in payload.get("parts", []):
        found = _find_part(part, mime)
        if found:
            return found
    return ""


def html_to_text(raw: str) -> str:
    text = re.sub(r"(?is)<(script|style|head).*?</\1>", " ", raw)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>|</li>", "\n", text)
    return html.unescape(re.sub(r"<[^>]+>", " ", text))


def clean_text(text: str) -> str:
    """Remove quoted replies, long links and extra spaces so the model sees real content."""
    text = re.split(r"\n\s*On .{5,120} wrote:|\n-{2,}\s*Original Message|\n>+ ", text)[0]
    # keep only the link's domain: short for the model, but still useful for phishing checks
    text = re.sub(r"https?://([^/\s?#]+)\S*", r"[link: \1]", text)
    text = re.sub(r"(\[link: [^\]]+\]\s*){3,}", "[links] ", text)
    text = re.sub(r"[ \t‌​\xa0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def read_body(service: Any, email_id: str) -> str:
    """Full email body as clean text (plain text preferred, HTML as fallback)."""
    msg = service.users().messages().get(userId="me", id=email_id, format="full").execute()
    payload = msg.get("payload", {})
    text = _find_part(payload, "text/plain")
    if len(text.strip()) < 40:
        html_part = _find_part(payload, "text/html")
        if html_part:
            text = html_to_text(html_part)
    return clean_text(text or msg.get("snippet", ""))[:MAX_BODY_CHARS]


# ---------- Phase 3: sent mail (for style) and drafts ----------

def list_sent_bodies(service: Any, count: int = 6) -> list[str]:
    """Your own recent sent emails as clean text, so the AI can copy your writing style."""
    resp = service.users().messages().list(userId="me", labelIds=["SENT"],
                                           maxResults=count * 2).execute()
    bodies = []
    for m in resp.get("messages", []):
        text = read_body(service, m["id"])
        if len(text) > 30:  # skip empty or one-word mails
            bodies.append(text[:600])
        if len(bodies) >= count:
            break
    return bodies


def get_reply_meta(service: Any, email_id: str) -> dict[str, str]:
    """Headers needed to reply inside the same Gmail conversation (thread)."""
    msg = service.users().messages().get(
        userId="me", id=email_id, format="metadata",
        metadataHeaders=["From", "Reply-To", "Subject", "Message-ID", "References"]).execute()
    headers = msg.get("payload", {}).get("headers", [])
    return {
        "thread_id": msg.get("threadId", ""),
        "to": _header(headers, "Reply-To") or _header(headers, "From"),
        "subject": _header(headers, "Subject"),
        "message_id": _header(headers, "Message-ID"),
        "references": _header(headers, "References"),
    }


def build_reply_raw(meta: dict[str, str], body: str) -> str:
    """Build the reply as a raw email (base64url), threaded under the original message."""
    from email.mime.text import MIMEText

    subject = meta["subject"]
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"
    message = MIMEText(body, "plain", "utf-8")
    message["To"] = meta["to"]
    message["Subject"] = subject
    if meta.get("message_id"):
        message["In-Reply-To"] = meta["message_id"]
        message["References"] = f"{meta.get('references', '')} {meta['message_id']}".strip()
    return base64.urlsafe_b64encode(message.as_bytes()).decode()


def create_draft(service: Any, email_id: str, body: str) -> str:
    """Save a reply as a Gmail DRAFT (never sends). Returns the draft id."""
    meta = get_reply_meta(service, email_id)
    draft = service.users().drafts().create(
        userId="me",
        body={"message": {"raw": build_reply_raw(meta, body), "threadId": meta["thread_id"]}},
    ).execute()
    return draft["id"]


def is_no_reply(address: str) -> bool:
    """Replying to noreply@... addresses goes nowhere, so we don't offer it."""
    from agents.signals import is_no_reply as _is_no_reply
    return _is_no_reply(address)
