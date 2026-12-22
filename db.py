"""SQLite storage: emails, feedback, actions, reply drafts and settings."""
import sqlite3
from contextlib import closing

from config import DB_PATH, MAX_JOB_ATTEMPTS

ACTION_CATEGORIES_SKIPPED = ("promo", "suspicious")  # never extract actions from these
MIN_PRIORITY_FOR_ACTIONS = 3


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
        CREATE TABLE IF NOT EXISTS actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email_id TEXT REFERENCES emails(id),
            type TEXT, title TEXT, date TEXT, time TEXT,
            duration_minutes INTEGER, details TEXT, confidence REAL,
            status TEXT DEFAULT 'pending',   -- pending / done / rejected / failed
            result TEXT,                     -- calendar link, or error message
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(email_id, title)          -- no duplicate actions
        );
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY, value TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS labels (
            email_id TEXT PRIMARY KEY REFERENCES emails(id),   -- your "true" answer for eval
            priority INTEGER, category TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS replies (
            email_id TEXT PRIMARY KEY REFERENCES emails(id),   -- one draft per email
            body TEXT,
            status TEXT DEFAULT 'draft',    -- draft / saved / discarded
            gmail_draft_id TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS jobs (          -- autopilot: one row per email it has handled
            email_id TEXT PRIMARY KEY,             -- no FK: a failed triage has no emails row
            status TEXT,                           -- done / retry / needs_human
            attempts INTEGER DEFAULT 0,
            last_error TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS agent_runs (    -- the trace: every agent step, for debugging
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email_id TEXT, step INTEGER, agent TEXT, ok INTEGER, seconds REAL, detail TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        # Migration: databases from Phase 1 don't have this column yet.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(emails)")}
        if "actions_checked" not in columns:
            conn.execute("ALTER TABLE emails ADD COLUMN actions_checked INTEGER DEFAULT 0")


# ---------- emails ----------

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


def get_email(email_id: str) -> dict | None:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
        return dict(row) if row else None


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
        if vote > 0:  # 👍 = the model was right, so its answer becomes the label
            conn.execute("""INSERT OR IGNORE INTO labels (email_id, priority, category)
                            SELECT id, priority, category FROM emails WHERE id = ?""", (email_id,))


# ---------- actions ----------

def emails_needing_actions() -> list[dict]:
    """Important emails we haven't checked for actions yet (includes old Phase 1 emails)."""
    with closing(_connect()) as conn:
        rows = conn.execute(
            f"""SELECT * FROM emails
                WHERE actions_checked = 0 AND priority >= ?
                  AND category NOT IN ({",".join("?" * len(ACTION_CATEGORIES_SKIPPED))})
                ORDER BY timestamp DESC""",
            (MIN_PRIORITY_FOR_ACTIONS, *ACTION_CATEGORIES_SKIPPED),
        ).fetchall()
        return [dict(r) for r in rows]


def save_actions(email_id: str, actions: list) -> int:
    """Store extracted actions as 'pending' and mark the email as checked."""
    with closing(_connect()) as conn, conn:
        before = conn.total_changes
        for a in actions:
            conn.execute(
                """INSERT OR IGNORE INTO actions
                   (email_id, type, title, date, time, duration_minutes, details, confidence)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (email_id, a.type, a.title, a.date, a.time, a.duration_minutes,
                 a.details, a.confidence),
            )
        added = conn.total_changes - before
        conn.execute("UPDATE emails SET actions_checked = 1 WHERE id = ?", (email_id,))
        return added


def get_actions(status: str | None = None) -> list[dict]:
    query = """SELECT a.*, e.subject AS email_subject, e.sender AS email_sender
               FROM actions a JOIN emails e ON e.id = a.email_id"""
    params: tuple = ()
    if status:
        query += " WHERE a.status = ?"
        params = (status,)
    query += " ORDER BY CASE WHEN a.date = '' THEN 1 ELSE 0 END, a.date, a.time"
    with closing(_connect()) as conn:
        return [dict(r) for r in conn.execute(query, params).fetchall()]


def update_action(action_id: int, **fields) -> None:
    allowed = {"title", "date", "time", "details", "status", "result", "type"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return
    assignments = ", ".join(f"{k} = ?" for k in fields)
    with closing(_connect()) as conn, conn:
        conn.execute(f"UPDATE actions SET {assignments} WHERE id = ?", (*fields.values(), action_id))


# ---------- settings (e.g. your writing-style profile) ----------

def get_setting(key: str) -> str | None:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None


def set_setting(key: str, value: str) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))


# ---------- reply drafts ----------

def get_reply(email_id: str) -> dict | None:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT * FROM replies WHERE email_id = ?", (email_id,)).fetchone()
        return dict(row) if row else None


def save_reply(email_id: str, body: str, status: str = "draft", gmail_draft_id: str = "") -> None:
    with closing(_connect()) as conn, conn:
        conn.execute(
            """INSERT OR REPLACE INTO replies (email_id, body, status, gmail_draft_id, updated_at)
               VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)""",
            (email_id, body, status, gmail_draft_id),
        )


def get_replies(status: str | None = None) -> list[dict]:
    query = """SELECT r.*, e.subject, e.sender FROM replies r
               JOIN emails e ON e.id = r.email_id"""
    params: tuple = ()
    if status:
        query += " WHERE r.status = ?"
        params = (status,)
    with closing(_connect()) as conn:
        return [dict(r) for r in conn.execute(query + " ORDER BY r.updated_at DESC", params)]


# ---------- labels (Phase 6: your ground truth for evaluation) ----------

def save_label(email_id: str, priority: int, category: str) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute("INSERT OR REPLACE INTO labels (email_id, priority, category) VALUES (?, ?, ?)",
                     (email_id, priority, category))


def get_labeled_emails() -> list[dict]:
    with closing(_connect()) as conn:
        rows = conn.execute("""
            SELECT e.*, l.priority AS label_priority, l.category AS label_category
            FROM labels l JOIN emails e ON e.id = l.email_id
            ORDER BY e.timestamp DESC""").fetchall()
        return [dict(r) for r in rows]


def get_label(email_id: str) -> dict | None:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT * FROM labels WHERE email_id = ?", (email_id,)).fetchone()
        return dict(row) if row else None


# ---------- autopilot: jobs (what happened to each email) and the agent trace ----------

def job_should_run(email_id: str) -> bool:
    """New emails and emails waiting for a retry. 'done' and 'needs_human' are left alone."""
    with closing(_connect()) as conn:
        row = conn.execute("SELECT status, attempts FROM jobs WHERE email_id = ?",
                           (email_id,)).fetchone()
    return row is None or (row["status"] == "retry" and row["attempts"] < MAX_JOB_ATTEMPTS)


def handled_ids() -> set[str]:
    """Emails autopilot is finished with (done, parked for a human, or out of retries)."""
    with closing(_connect()) as conn:
        rows = conn.execute("SELECT email_id, status, attempts FROM jobs").fetchall()
    return {r["email_id"] for r in rows
            if r["status"] != "retry" or r["attempts"] >= MAX_JOB_ATTEMPTS}


def record_job(email_id: str, status: str, error: str = "") -> str:
    """Save the outcome. Too many failed tries turns 'retry' into 'needs_human'. Returns the final status."""
    with closing(_connect()) as conn, conn:
        row = conn.execute("SELECT attempts FROM jobs WHERE email_id = ?", (email_id,)).fetchone()
        attempts = (row["attempts"] if row else 0) + (1 if status == "retry" else 0)
        if status == "retry" and attempts >= MAX_JOB_ATTEMPTS:
            status, error = "needs_human", f"gave up after {attempts} tries: {error}"
        conn.execute("""INSERT OR REPLACE INTO jobs (email_id, status, attempts, last_error, updated_at)
                        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)""",
                     (email_id, status, attempts, error[:500]))
    return status


def get_jobs(status: str | None = None) -> list[dict]:
    query = """SELECT j.*, e.subject, e.sender FROM jobs j LEFT JOIN emails e ON e.id = j.email_id"""
    params: tuple = ()
    if status:
        query += " WHERE j.status = ?"
        params = (status,)
    with closing(_connect()) as conn:
        return [dict(r) for r in conn.execute(query + " ORDER BY j.updated_at DESC", params)]


def log_agent_run(email_id: str, step: int, agent: str, ok: bool, seconds: float, detail: str) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute("""INSERT INTO agent_runs (email_id, step, agent, ok, seconds, detail)
                        VALUES (?, ?, ?, ?, ?, ?)""",
                     (email_id, step, agent, int(ok), round(seconds, 2), detail[:300]))


def get_agent_runs(limit: int = 80) -> list[dict]:
    with closing(_connect()) as conn:
        rows = conn.execute("""SELECT r.*, e.subject FROM agent_runs r
                               LEFT JOIN emails e ON e.id = r.email_id
                               ORDER BY r.id DESC LIMIT ?""", (limit,)).fetchall()
        return [dict(r) for r in rows]
