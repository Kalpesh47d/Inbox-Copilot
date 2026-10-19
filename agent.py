
import base64
import hashlib
import json
import os
from typing import Any

from dotenv import load_dotenv
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from ollama import Client, ResponseError

load_dotenv()

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
MAX_EMAILS = 10
MAX_TURNS = MAX_EMAILS + 2

SYSTEM_PROMPT = """You are a Gmail assistant. Start by calling search_emails to find the latest
10 messages from the Gmail inbox or starred messages, excluding Promotions. Do not invent
emails or message IDs. Python will combine the message contents and ask you for one short
digest, not a separate summary for each email."""

EMAIL_DIGEST_PROMPT = """Write one short, simple digest of the supplied emails.
Every email must be covered; do not skip any. Emails from real people (not automated
senders) are the most important: give each its own bullet first, naming the sender.
Then group the automated emails by topic in at most 3 more short bullets.
Mention any clear action the user needs to take. Use only facts present in the email
data; do not invent. If there is no action needed, do not add an action section."""
MAX_BODY_CHARS = 1500

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_emails",
            "description": (
                "Find the latest 10 Gmail messages that are in the inbox or starred, "
                "excluding Promotions."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


def get_gmail_service(email_address: str) -> Any:
    """Sign in to the requested Gmail account and return its Gmail API client."""
    token_name = hashlib.sha256(email_address.casefold().encode("utf-8")).hexdigest()[:16]
    token_path = f"token_{token_name}.json"
    credentials = None
    if os.path.exists(token_path):
        credentials = Credentials.from_authorized_user_file(token_path, SCOPES)

    if not credentials or not credentials.valid:
        if credentials and credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
            credentials = flow.run_local_server(
                port=0,
                prompt="select_account",
                login_hint=email_address,
            )

    gmail = build("gmail", "v1", credentials=credentials)
    profile = gmail.users().getProfile(userId="me").execute()
    actual_email = profile.get("emailAddress", "")
    if actual_email.casefold() != email_address.casefold():
        raise RuntimeError(
            f"Signed in as {actual_email}, but you requested {email_address}. "
            "Run the program again and choose the matching Google account."
        )

    with open(token_path, "w", encoding="utf-8") as token_file:
        token_file.write(credentials.to_json())

    return gmail


def get_header(headers: list[dict[str, Any]], name: str) -> str:
    """Return an email header value, or an empty string when it is missing."""
    return next(
        (header["value"] for header in headers if header["name"].lower() == name.lower()),
        "",
    )


def extract_text(payload: dict[str, Any]) -> str:
    """Get the plain-text body from an email, including multipart emails."""
    body = payload.get("body", {}).get("data")
    if payload.get("mimeType") == "text/plain" and body:
        body += "=" * (-len(body) % 4)
        return base64.urlsafe_b64decode(body).decode("utf-8", errors="ignore")

    for part in payload.get("parts", []):
        text = extract_text(part)
        if text:
            return text
    return ""


def search_emails(gmail: Any) -> list[dict[str, str]]:
    """Return up to ten newest inbox or starred emails, excluding promotions."""
    response = gmail.users().messages().list(
        userId="me",
        q="{in:inbox is:starred} -category:promotions",
        maxResults=MAX_EMAILS,
    ).execute()

    emails = []
    for message in response.get("messages", []):
        email = gmail.users().messages().get(
            userId="me",
            id=message["id"],
            format="metadata",
            metadataHeaders=["From", "Subject", "Date"],
        ).execute()
        headers = email.get("payload", {}).get("headers", [])
        emails.append(
            {
                "id": message["id"],
                "from": get_header(headers, "From"),
                "subject": get_header(headers, "Subject"),
                "date": get_header(headers, "Date"),
                "snippet": email.get("snippet", ""),
            }
        )
    return emails


def read_email(gmail: Any, message_id: str) -> dict[str, str]:
    """Read one email's headers and the start of its plain text."""
    email = gmail.users().messages().get(
        userId="me", id=message_id, format="full"
    ).execute()
    payload = email.get("payload", {})
    headers = payload.get("headers", [])
    body = extract_text(payload) or email.get("snippet", "")
    return {
        "from": get_header(headers, "From"),
        "subject": get_header(headers, "Subject"),
        "date": get_header(headers, "Date"),
        "body": body[:MAX_BODY_CHARS],
    }


def format_emails(emails: list[dict[str, str]]) -> str:
    """Lay out emails as plain text, which small models read better than JSON."""
    return "\n\n".join(
        f"Email {number}\nFrom: {email['from']}\nSubject: {email['subject']}\n"
        f"Date: {email['date']}\n{email['body']}"
        for number, email in enumerate(emails, 1)
    )


def run_tool(gmail: Any, name: str, inputs: dict[str, Any]) -> Any:
    """Run one of the tools requested by the model."""
    if name == "search_emails":
        return search_emails(gmail)
    if name == "read_email":
        message_id = inputs.get("message_id") or inputs.get("id")
        if not message_id:
            return {"error": "read_email needs message_id: use the email id from search_emails."}
        return read_email(gmail, message_id)
    return {"error": f"Unknown tool: {name}"}


def run_agent() -> None:
    """Run the model/tool loop and print the email summary."""
    model = os.getenv("OLLAMA_MODEL", "llama3.2:1b")
    client = Client(host=os.getenv("OLLAMA_HOST", "http://localhost:11434"))
    try:
        client.show(model)
    except ResponseError as error:
        if error.status_code == 404:
            raise RuntimeError(
                f"Ollama model '{model}' is not installed. Download it with: ollama pull {model}"
            ) from error
        raise RuntimeError(
            "Ollama is not responding. Open the Ollama app and try again."
        ) from error
    except Exception as error:
        raise RuntimeError(
            "Ollama is not responding. Open the Ollama app and try again."
        ) from error

    email_address = input("Gmail address to summarize: ").strip()
    if "@" not in email_address or email_address.startswith("@"):
        raise ValueError("Enter a valid Gmail address to continue.")

    gmail = get_gmail_service(email_address)
    messages: list[Any] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": "Summarize my 10 latest Inbox or starred emails, excluding promotions.",
        },
    ]
    found_emails: list[dict[str, str]] = []
    search_was_run = False

    for _ in range(MAX_TURNS):
        response = client.chat(
            model=model,
            options={"num_predict": 3000},
            stream=False,
            tools=TOOLS,
            messages=messages,
        )

        if not response.message.tool_calls:
            break

        messages.append(response.message)
        for tool_call in response.message.tool_calls:
            name = tool_call.function.name
            inputs = tool_call.function.arguments
            print(f"[agent] running {name}")
            if name == "search_emails":
                if not search_was_run:
                    found_emails = run_tool(gmail, name, inputs)
                    search_was_run = True
                result = found_emails
            else:
                result = run_tool(gmail, name, inputs)
            messages.append(
                {
                    "role": "tool",
                    "tool_name": name,
                    "content": json.dumps(result),
                }
            )

    if not search_was_run:
        print("[agent] searching Gmail directly because the model did not call its search tool")
        found_emails = search_emails(gmail)

    if not found_emails:
        print("No matching Inbox or starred emails found.")
        return

    emails_to_summarize = [read_email(gmail, email["id"]) for email in found_emails]
    digest = client.chat(
        model=model,
        messages=[
            {"role": "system", "content": EMAIL_DIGEST_PROMPT},
            {"role": "user", "content": format_emails(emails_to_summarize)},
        ],
        # Ollama's default context (4096 tokens) silently truncates five email bodies.
        options={"temperature": 0, "num_predict": 300, "num_ctx": 8192},
        stream=False,
    )
    print(f"Brief digest of {len(emails_to_summarize)} email(s):\n")
    print(digest.message.content.strip())


if __name__ == "__main__":
    run_agent()
