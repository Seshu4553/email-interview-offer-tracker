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
                candidate_name TEXT DEFAULT '',
                candidate_email TEXT DEFAULT '',
                is_forwarded INTEGER DEFAULT 0,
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
        if "candidate_name" not in cols:
            conn.execute("ALTER TABLE tracked_emails ADD COLUMN candidate_name TEXT DEFAULT ''")
        if "candidate_email" not in cols:
            conn.execute("ALTER TABLE tracked_emails ADD COLUMN candidate_email TEXT DEFAULT ''")
        if "is_forwarded" not in cols:
            conn.execute("ALTER TABLE tracked_emails ADD COLUMN is_forwarded INTEGER DEFAULT 0")
        conn.commit()


def email_exists(account_email: str, message_id: str) -> bool:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM tracked_emails WHERE account_email = ? AND message_id = ?",
            (account_email, message_id),
        ).fetchone()
        return row is not None


def insert_tracked_email(record: dict):
    payload = {
        "account_email": record.get("account_email", ""),
        "message_id": record.get("message_id", ""),
        "received_date": record.get("received_date", ""),
        "subject": record.get("subject", ""),
        "sender": record.get("sender", ""),
        "candidate_name": record.get("candidate_name", ""),
        "candidate_email": record.get("candidate_email", ""),
        "is_forwarded": 1 if record.get("is_forwarded") else 0,
        "category": record.get("category", "Other"),
        "company": record.get("company", ""),
        "role": record.get("role", ""),
        "key_date": record.get("key_date", ""),
        "summary": record.get("summary", ""),
    }
    with get_connection() as conn:
        conn.execute("""
            INSERT OR IGNORE INTO tracked_emails
            (account_email, message_id, received_date, subject, sender, candidate_name, candidate_email, is_forwarded, category, company, role, key_date, summary)
            VALUES (:account_email, :message_id, :received_date, :subject, :sender, :candidate_name, :candidate_email, :is_forwarded, :category, :company, :role, :key_date, :summary)
        """, payload)
        conn.commit()


def list_tracked_emails(
    category: str | None = None,
    date_filter: str | None = None,
    account_filter: str | None = None,
):
    query = "SELECT * FROM tracked_emails WHERE 1=1"
    params = []

    if category and category in ("Interview", "Offer", "Documents"):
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


def list_candidates_summary(
    date_filter: str | None = None,
    account_filter: str | None = None,
):
    query = """
        SELECT
            COALESCE(NULLIF(TRIM(candidate_name), ''), NULLIF(TRIM(sender), ''), account_email, 'Unknown Candidate') AS candidate_label,
            MAX(COALESCE(NULLIF(TRIM(candidate_email), ''), account_email, '')) AS email_ref,
            COUNT(*) AS total_mails,
            SUM(CASE WHEN category = 'Interview' THEN 1 ELSE 0 END) AS interview_count,
            SUM(CASE WHEN category = 'Offer' THEN 1 ELSE 0 END) AS offer_count,
            SUM(CASE WHEN category = 'Documents' THEN 1 ELSE 0 END) AS documents_count,
            MAX(received_date) AS latest_date
        FROM tracked_emails
        WHERE 1=1
    """
    params = []

    if date_filter:
        query += " AND received_date = ?"
        params.append(date_filter)

    if account_filter:
        query += " AND account_email = ?"
        params.append(account_filter)

    query += """
        GROUP BY candidate_label
        ORDER BY total_mails DESC, candidate_label ASC
    """

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]