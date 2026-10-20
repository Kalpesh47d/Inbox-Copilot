"""Find where an email went in the account the app reads (Inbox, Spam, Trash, archived...).
Run:  python check_mail.py sender@example.com
"""
import sys

from gmail_client import _header, get_service

sender = sys.argv[1] if len(sys.argv) > 1 else "sender@example.com"
service = get_service()
account = service.users().getProfile(userId="me").execute()["emailAddress"]
print(f"App is reading: {account}")

resp = service.users().messages().list(
    userId="me", q=f"from:{sender} newer_than:7d", includeSpamTrash=True, maxResults=10
).execute()
messages = resp.get("messages", [])
if not messages:
    print(f"No email from {sender} in the last 7 days, not even in Spam or Trash.")
for m in messages:
    msg = service.users().messages().get(userId="me", id=m["id"], format="metadata",
                                         metadataHeaders=["Subject", "Date"]).execute()
    headers = msg["payload"]["headers"]
    labels = msg.get("labelIds", [])
    where = ("INBOX" if "INBOX" in labels else "SPAM" if "SPAM" in labels
             else "TRASH" if "TRASH" in labels else "ARCHIVED (not in Inbox)")
    print(f"- {_header(headers, 'Date')} | {_header(headers, 'Subject')} | where: {where} | {labels}")
