import sqlite3
from pathlib import Path

DB_PATH = Path("tracker.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tracked_emails (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_email TEXT DEFAULT '',
                message_id TEXT NOT NULL,
                received_date TEXT DEFAULT '',
                subject TEXT,
                sender TEXT,
                category TEXT NOT NULL,
                company TEXT,
                role TEXT,
                key_date TEXT,
                summary TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(account_email, message_id)
            )
        """)
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(tracked_emails)").fetchall()
        }
        if "account_email" not in cols:
            conn.execute("ALTER TABLE tracked_emails ADD COLUMN account_email TEXT DEFAULT ''")
        if "received_date" not in cols:
            conn.execute("ALTER TABLE tracked_emails ADD COLUMN received_date TEXT DEFAULT ''")
        conn.commit()


def email_exists(account_email: str, message_id: str) -> bool:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM tracked_emails WHERE account_email = ? AND message_id = ?",
            (account_email, message_id),
        ).fetchone()
        return row is not None


def insert_tracked_email(record: dict):
    with get_connection() as conn:
        conn.execute("""
            INSERT OR IGNORE INTO tracked_emails
            (account_email, message_id, received_date, subject, sender, category, company, role, key_date, summary)
            VALUES (:account_email, :message_id, :received_date, :subject, :sender, :category, :company, :role, :key_date, :summary)
        """, record)
        conn.commit()


def list_tracked_emails(
    category: str | None = None,
    date_filter: str | None = None,
    account_filter: str | None = None,
):
    query = "SELECT * FROM tracked_emails WHERE 1=1"
    params = []

    if category and category in ("Interview", "Offer"):
        query += " AND category = ?"
        params.append(category)

    if date_filter:
        query += " AND received_date = ?"
        params.append(date_filter)

    if account_filter:
        query += " AND account_email = ?"
        params.append(account_filter)

    query += " ORDER BY received_date DESC, id DESC"

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]