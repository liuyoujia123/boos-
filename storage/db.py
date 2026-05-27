"""SQLite数据库管理"""
import sqlite3
import json
from datetime import datetime
from pathlib import Path
from config.settings import get_db_path
from utils.logger import get_logger

logger = get_logger("db")


class Database:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or get_db_path()
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_tables()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_tables(self):
        with self._get_conn() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    salary TEXT DEFAULT '',
                    city TEXT DEFAULT '',
                    experience TEXT DEFAULT '',
                    tags TEXT DEFAULT '[]',
                    jd_text TEXT DEFAULT '',
                    match_score INTEGER DEFAULT 0,
                    match_reason TEXT DEFAULT '',
                    status TEXT DEFAULT 'viewed',
                    created_at TEXT,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS applications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    job_title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    applied_at TEXT,
                    status TEXT DEFAULT 'applied',
                    greeting_sent TEXT DEFAULT '',
                    hr_reply TEXT DEFAULT '',
                    hr_reply_at TEXT DEFAULT '',
                    FOREIGN KEY (job_id) REFERENCES jobs(id)
                );

                CREATE TABLE IF NOT EXISTS chat_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    hr_name TEXT DEFAULT '',
                    last_message TEXT DEFAULT '',
                    last_message_from TEXT DEFAULT '',
                    status TEXT DEFAULT 'waiting',
                    created_at TEXT,
                    updated_at TEXT,
                    FOREIGN KEY (job_id) REFERENCES jobs(id)
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
                CREATE INDEX IF NOT EXISTS idx_jobs_url ON jobs(url);
                CREATE INDEX IF NOT EXISTS idx_applications_job_id ON applications(job_id);
            """)
            conn.commit()
        logger.debug("数据库表初始化完成")

    # ── Job CRUD ───────────────────────────────────────

    def job_exists(self, job_id: str) -> bool:
        with self._get_conn() as conn:
            row = conn.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return row is not None

    def job_exists_by_url(self, url: str) -> bool:
        with self._get_conn() as conn:
            row = conn.execute("SELECT 1 FROM jobs WHERE url = ?", (url,)).fetchone()
            return row is not None

    def save_job(self, job_dict: dict) -> bool:
        """保存或更新岗位。返回 True 表示新插入"""
        with self._get_conn() as conn:
            existing = conn.execute("SELECT id FROM jobs WHERE id = ?", (job_dict["id"],)).fetchone()
            if existing:
                fields = ", ".join(f"{k} = ?" for k in job_dict if k != "id")
                values = [job_dict[k] for k in job_dict if k != "id"] + [job_dict["id"]]
                conn.execute(f"UPDATE jobs SET {fields} WHERE id = ?", values)
                conn.commit()
                return False
            else:
                fields = ", ".join(job_dict.keys())
                placeholders = ", ".join("?" for _ in job_dict)
                conn.execute(
                    f"INSERT INTO jobs ({fields}) VALUES ({placeholders})",
                    list(job_dict.values()),
                )
                conn.commit()
                return True

    def get_job(self, job_id: str) -> dict | None:
        with self._get_conn() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return dict(row) if row else None

    def get_jobs_by_status(self, status: str, limit: int = 50) -> list[dict]:
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_job_status(self, job_id: str, status: str, match_score: int = 0, match_reason: str = ""):
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, match_score = ?, match_reason = ?, updated_at = ? WHERE id = ?",
                (status, match_score, match_reason, datetime.now().isoformat(), job_id),
            )
            conn.commit()

    def get_skipped_job_urls(self) -> set[str]:
        with self._get_conn() as conn:
            rows = conn.execute("SELECT url FROM jobs WHERE status IN ('skipped', 'applied', 'failed')").fetchall()
            return {r["url"] for r in rows}

    # ── Application CRUD ───────────────────────────────

    def save_application(self, app_dict: dict):
        with self._get_conn() as conn:
            fields = ", ".join(app_dict.keys())
            placeholders = ", ".join("?" for _ in app_dict)
            conn.execute(
                f"INSERT INTO applications ({fields}) VALUES ({placeholders})",
                list(app_dict.values()),
            )
            conn.commit()

    def get_applications_today(self) -> int:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) as cnt FROM applications WHERE applied_at >= ?",
                (today,),
            ).fetchone()
            return row["cnt"] if row else 0

    def get_applications_this_hour(self) -> int:
        hour_start = datetime.now().replace(minute=0, second=0, microsecond=0).isoformat()
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) as cnt FROM applications WHERE applied_at >= ?",
                (hour_start,),
            ).fetchone()
            return row["cnt"] if row else 0

    # ── Chat Session CRUD ──────────────────────────────

    def save_chat_session(self, chat_dict: dict):
        with self._get_conn() as conn:
            fields = ", ".join(chat_dict.keys())
            placeholders = ", ".join("?" for _ in chat_dict)
            conn.execute(
                f"INSERT OR REPLACE INTO chat_sessions ({fields}) VALUES ({placeholders})",
                list(chat_dict.values()),
            )
            conn.commit()

    def get_active_chats(self) -> list[dict]:
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM chat_sessions WHERE status != 'closed'"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_chat_by_job_id(self, job_id: str) -> dict | None:
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM chat_sessions WHERE job_id = ?", (job_id,)
            ).fetchone()
            return dict(row) if row else None
