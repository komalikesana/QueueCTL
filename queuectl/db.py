# queuectl/db.py
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from .models import Job, utc_now_str

DB_PATH = "queue.db"


def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def db_cursor(db_path: str = DB_PATH):
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        yield cur
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: str = DB_PATH) -> None:
    with db_cursor(db_path) as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                command TEXT NOT NULL,
                state TEXT NOT NULL,
                attempts INTEGER NOT NULL,
                max_retries INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                run_after TEXT NOT NULL,
                last_error TEXT,
                worker_name TEXT
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS config (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS workers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                started_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1
            )
            """
        )
    # Ensure some defaults
    ensure_default_config("max_retries", "3", db_path)
    ensure_default_config("backoff_base", "2", db_path)
    ensure_default_config("shutdown", "0", db_path)


def ensure_default_config(key: str, default: str, db_path: str = DB_PATH) -> None:
    if get_config(key, db_path) is None:
        set_config(key, default, db_path)


def set_config(key: str, value: str, db_path: str = DB_PATH) -> None:
    with db_cursor(db_path) as cur:
        cur.execute(
            """
            INSERT INTO config (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """,
            (key, value),
        )


def get_config(key: str, db_path: str = DB_PATH) -> Optional[str]:
    with db_cursor(db_path) as cur:
        cur.execute("SELECT value FROM config WHERE key = ?", (key,))
        row = cur.fetchone()
        return row["value"] if row else None


def enqueue_job(job: Job, db_path: str = DB_PATH) -> None:
    with db_cursor(db_path) as cur:
        cur.execute(
            """
            INSERT INTO jobs (
                id, command, state, attempts, max_retries,
                created_at, updated_at, run_after, last_error, worker_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job.id,
                job.command,
                job.state,
                job.attempts,
                job.max_retries,
                job.created_at,
                job.updated_at,
                job.run_after,
                job.last_error,
                None,
            ),
        )


def list_jobs_by_state(state: Optional[str], limit: int = 50, db_path: str = DB_PATH) -> List[sqlite3.Row]:
    with db_cursor(db_path) as cur:
        if state:
            cur.execute(
                "SELECT * FROM jobs WHERE state = ? ORDER BY created_at LIMIT ?",
                (state, limit),
            )
        else:
            cur.execute("SELECT * FROM jobs ORDER BY created_at LIMIT ?", (limit,))
        return cur.fetchall()


def get_job(job_id: str, db_path: str = DB_PATH) -> Optional[sqlite3.Row]:
    with db_cursor(db_path) as cur:
        cur.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
        return cur.fetchone()


def update_job_state(
    job_id: str,
    state: str,
    attempts: Optional[int] = None,
    run_after: Optional[str] = None,
    last_error: Optional[str] = None,
    worker_name: Optional[str] = None,
    db_path: str = DB_PATH,
) -> None:
    fields = ["state = ?", "updated_at = ?"]
    params: List[Any] = [state, utc_now_str()]

    if attempts is not None:
        fields.append("attempts = ?")
        params.append(attempts)
    if run_after is not None:
        fields.append("run_after = ?")
        params.append(run_after)
    if last_error is not None:
        fields.append("last_error = ?")
        params.append(last_error)
    if worker_name is not None:
        fields.append("worker_name = ?")
        params.append(worker_name)

    params.append(job_id)
    with db_cursor(db_path) as cur:
        cur.execute(
            f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?",
            params,
        )


def register_worker(name: str, db_path: str = DB_PATH) -> int:
    now = utc_now_str()
    with db_cursor(db_path) as cur:
        cur.execute(
            """
            INSERT INTO workers (name, started_at, last_seen_at, active)
            VALUES (?, ?, ?, 1)
            """,
            (name, now, now),
        )
        return cur.lastrowid


def update_worker_heartbeat(worker_id: int, db_path: str = DB_PATH) -> None:
    with db_cursor(db_path) as cur:
        cur.execute(
            "UPDATE workers SET last_seen_at = ? WHERE id = ?",
            (utc_now_str(), worker_id),
        )


def deactivate_worker(worker_id: int, db_path: str = DB_PATH) -> None:
    with db_cursor(db_path) as cur:
        cur.execute(
            "UPDATE workers SET active = 0, last_seen_at = ? WHERE id = ?",
            (utc_now_str(), worker_id),
        )


def get_workers(db_path: str = DB_PATH) -> List[sqlite3.Row]:
    with db_cursor(db_path) as cur:
        cur.execute("SELECT * FROM workers ORDER BY started_at")
        return cur.fetchall()


def get_summary(db_path: str = DB_PATH) -> Dict[str, int]:
    with db_cursor(db_path) as cur:
        cur.execute("SELECT state, COUNT(*) as c FROM jobs GROUP BY state")
        rows = cur.fetchall()
    summary = {row["state"]: row["c"] for row in rows}
    return summary


def get_next_runnable_job(now: str, db_path: str = DB_PATH) -> Optional[sqlite3.Row]:
    """
    Atomically claim the next job that is pending/failed and ready (run_after <= now).
    We use a transaction to avoid two workers taking the same job.
    """
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        cur.execute("BEGIN IMMEDIATE")
        cur.execute(
            """
            SELECT id FROM jobs
            WHERE state IN ('pending', 'failed') AND run_after <= ?
            ORDER BY created_at
            LIMIT 1
            """,
            (now,),
        )
        row = cur.fetchone()
        if not row:
            conn.commit()
            return None
        job_id = row["id"]
        cur.execute(
            """
            UPDATE jobs
            SET state = 'processing', updated_at = ?
            WHERE id = ? AND state IN ('pending', 'failed')
            """,
            (utc_now_str(), job_id),
        )
        if cur.rowcount == 0:
            # someone else grabbed it
            conn.commit()
            return None
        cur.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
        job_row = cur.fetchone()
        conn.commit()
        return job_row
    finally:
        conn.close()
