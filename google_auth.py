"""Google sign-in shared by Gmail and Calendar. One token.json for both."""
# Note: gmail.compose technically allows sending, but this app only ever calls drafts.create().
import os

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from config import GMAIL_ADDRESS

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",    # read mail (never send/delete)
    "https://www.googleapis.com/auth/calendar.events",   # create events you approve
    "https://www.googleapis.com/auth/gmail.compose",     # save reply DRAFTS you approve
]
TOKEN_PATH = "token.json"


def get_credentials() -> Credentials:
    """Reuse token.json; sign in again in the browser only when needed.

    If token.json was made in Phase 1 (Gmail only), it lacks the Calendar
    permission, so we ask once more. After that it is reused silently.
    """
    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH)
        if not creds.has_scopes(SCOPES):
            print("[auth] New permissions needed (Calendar / Gmail drafts). Opening browser to sign in...")
            creds = None

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception:
            creds = None  # refresh token revoked or expired: sign in again

    if not creds or not creds.valid:
        if os.getenv("AUTOPILOT_NONINTERACTIVE"):  # scheduled run: nobody is there to click in a browser
            from agents.errors import FatalError
            raise FatalError("Google sign-in has expired. Run `python orchestrator.py --dry-run` "
                             "once by hand to sign in again.")
        flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
        creds = flow.run_local_server(port=0, prompt="consent select_account",
                                      login_hint=GMAIL_ADDRESS or None)

    with open(TOKEN_PATH, "w", encoding="utf-8") as f:
        f.write(creds.to_json())
    return creds
