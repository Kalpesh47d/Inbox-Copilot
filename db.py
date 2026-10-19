"""SQLite storage: triaged emails and your thumbs up/down feedback."""
import sqlite3
from contextlib import closing

from config import DB_PATH


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # rows behave like dicts
    return conn


def init_db() -> None:
    with closing(_connect()) as conn, conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS emails (
            id TEXT PRIMARY KEY,
            sender TEXT, subject TEXT, date TEXT, snippet TEXT,
            timestamp INTEGER,
            priority INTEGER, category TEXT, summary TEXT, reason TEXT,
            triaged_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS feedback (
            email_id TEXT PRIMARY KEY REFERENCES emails(id),
            vote INTEGER,              -- +1 = correct, -1 = wrong
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)


def is_triaged(email_id: str) -> bool:
    with closing(_connect()) as conn:
        return conn.execute("SELECT 1 FROM emails WHERE id = ?", (email_id,)).fetchone() is not None


def save_email(email: dict, triage) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute(
            """INSERT OR REPLACE INTO emails
               (id, sender, subject, date, snippet, timestamp, priority, category, summary, reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (email["id"], email["sender"], email["subject"], email["date"], email["snippet"],
             email["timestamp"], triage.priority, triage.category, triage.summary, triage.reason),
        )


def get_emails() -> list[dict]:
    with closing(_connect()) as conn:
        rows = conn.execute("""
            SELECT e.*, f.vote FROM emails e LEFT JOIN feedback f ON f.email_id = e.id
            ORDER BY e.priority DESC, e.timestamp DESC""").fetchall()
        return [dict(r) for r in rows]


def save_feedback(email_id: str, vote: int) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute("INSERT OR REPLACE INTO feedback (email_id, vote) VALUES (?, ?)",
                     (email_id, vote))
