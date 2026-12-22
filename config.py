"""All settings in one place, read from the .env file."""
import os

from dotenv import load_dotenv

load_dotenv()

GMAIL_ADDRESS = os.getenv("GMAIL_ADDRESS", "")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
FETCH_COUNT = int(os.getenv("FETCH_COUNT", "10"))
USER_NAME = os.getenv("USER_NAME", "")  # used to sign reply drafts

DB_PATH = "inbox_copilot.db"
MAX_BODY_CHARS = 2000  # small models do better with short, clean input

# ---------- autopilot (agents/router.py + orchestrator.py) ----------
def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


AUTO_DRAFTS = _flag("AUTO_DRAFTS", "true")        # approved replies are saved to Gmail Drafts (never sent)
AUTO_CALENDAR = _flag("AUTO_CALENDAR", "true")    # confident, dated meetings/deadlines go to Calendar
AUTO_CALENDAR_MIN_CONF = float(os.getenv("AUTO_CALENDAR_MIN_CONF", "0.8"))
AUTO_CALENDAR_MIN_PRIORITY = 4   # P3 and below (newsletters, FYIs) wait for you instead of cluttering Calendar
MAX_STEPS = 8              # hard cap on agent calls for one email (stops loops)
MAX_REPLY_ROUNDS = 2       # reply <-> reviewer rewrites before giving up and asking the human
MAX_JOB_ATTEMPTS = 3       # runs per email before it is parked as 'needs_human'
EMAIL_TIME_BUDGET_S = 240  # wall-clock cap for one email
MAX_DRAFTS_PER_RUN = 5     # a runaway run can't flood Gmail Drafts
CIRCUIT_BREAKER = 3        # consecutive transient failures before the whole run stops
AUTOPILOT_FETCH_COUNT = 30   # how many newest inbox emails autopilot looks at per run
AUTOPILOT_MAX_AGE_DAYS = 3   # ...and it ignores anything older, so it never drafts replies to old mail
LOCK_STALE_MINUTES = 30      # a lock older than this is assumed to be left by a crashed run
