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
