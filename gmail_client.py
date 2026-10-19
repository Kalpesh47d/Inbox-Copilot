"""Gmail access: sign in, list inbox emails, read one email as clean text. Read-only."""
import base64
import html
import os
import re
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from config import GMAIL_ADDRESS, MAX_BODY_CHARS

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
TOKEN_PATH = "token.json"


def get_service() -> Any:
    """Sign in once in the browser; after that the saved token.json is reused."""
    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
            creds = flow.run_local_server(port=0, prompt="select_account",
                                          login_hint=GMAIL_ADDRESS or None)
        with open(TOKEN_PATH, "w", encoding="utf-8") as f:
            f.write(creds.to_json())

    service = build("gmail", "v1", credentials=creds)
    actual = service.users().getProfile(userId="me").execute().get("emailAddress", "")
    if GMAIL_ADDRESS and actual.casefold() != GMAIL_ADDRESS.casefold():
        os.remove(TOKEN_PATH)
        raise RuntimeError(f"Signed in as {actual}, but .env says {GMAIL_ADDRESS}. Run again.")
    return service


def _header(headers: list[dict], name: str) -> str:
    return next((h["value"] for h in headers if h["name"].lower() == name.lower()), "")


def list_inbox(service: Any, count: int) -> list[dict[str, Any]]:
    """Newest inbox emails (metadata only). Uses the INBOX label: no search-index delay."""
    resp = service.users().messages().list(userId="me", labelIds=["INBOX"],
                                           maxResults=count).execute()
    emails = []
    for m in resp.get("messages", []):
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
    text = re.sub(r"https?://\S+", "[link]", text)
    text = re.sub(r"(\[link\]\s*){2,}", "[link] ", text)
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
