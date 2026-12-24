import sqlite3
from datetime import datetime
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "live_analytics.db"
BACKUP_DIR = DATA_DIR / "backups"
DB_BUSY_TIMEOUT_SECONDS = 30
DB_BUSY_TIMEOUT_MS = DB_BUSY_TIMEOUT_SECONDS * 1000
DATA_TABLES = [
    "user_events",
    "live_user_behaviors",
    "lives",
    "users",
    "import_batches",
    "xiaoe_sync_jobs",
]


def connect_db(path=DB_PATH):
    is_memory_db = str(path) == ":memory:"
    if is_memory_db:
        conn = sqlite3.connect(path, timeout=DB_BUSY_TIMEOUT_SECONDS)
    else:
        db_path = Path(path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path, timeout=DB_BUSY_TIMEOUT_SECONDS)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {DB_BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create_schema(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS import_batches (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          source_type TEXT NOT NULL,
          source_path TEXT NOT NULL,
          row_count INTEGER NOT NULL DEFAULT 0,
          imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          notes TEXT
        );

        CREATE TABLE IF NOT EXISTS xiaoe_sync_jobs (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          status TEXT NOT NULL DEFAULT 'pending',
          requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          started_at TEXT,
          finished_at TEXT,
          user_start_date TEXT,
          user_end_date TEXT,
          live_start_date TEXT,
          live_end_date TEXT,
          overlap_days INTEGER NOT NULL DEFAULT 3,
          output_dir TEXT,
          user_imported INTEGER NOT NULL DEFAULT 0,
          live_files INTEGER NOT NULL DEFAULT 0,
          live_imported INTEGER NOT NULL DEFAULT 0,
          message TEXT,
          error TEXT
        );

        CREATE TABLE IF NOT EXISTS users (
          user_id TEXT PRIMARY KEY,
          nickname TEXT,
          real_name TEXT,
          mobile TEXT,
          city TEXT,
          region TEXT,
          registered_at TEXT,
          promoter_name TEXT,
          is_new_registered INTEGER NOT NULL DEFAULT 0,
          is_shill INTEGER NOT NULL DEFAULT 0,
          shill_reason TEXT,
          shill_marked_at TEXT,
          shill_manual_override INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS lives (
          live_id TEXT PRIMARY KEY,
          title TEXT NOT NULL,
          live_start_at TEXT,
          live_end_at TEXT,
          source_file TEXT,
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS live_user_behaviors (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          live_id TEXT NOT NULL,
          user_id TEXT NOT NULL,
          first_entered_at TEXT,
          last_left_at TEXT,
          enter_count INTEGER NOT NULL DEFAULT 0,
          stay_seconds INTEGER NOT NULL DEFAULT 0,
          total_watch_seconds INTEGER NOT NULL DEFAULT 0,
          live_watch_seconds INTEGER NOT NULL DEFAULT 0,
          replay_watch_seconds INTEGER NOT NULL DEFAULT 0,
          comment_count INTEGER NOT NULL DEFAULT 0,
          share_count INTEGER NOT NULL DEFAULT 0,
          like_count INTEGER NOT NULL DEFAULT 0,
          raw_json TEXT,
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          UNIQUE(live_id, user_id),
          FOREIGN KEY(live_id) REFERENCES lives(live_id),
          FOREIGN KEY(user_id) REFERENCES users(user_id)
        );

        CREATE TABLE IF NOT EXISTS user_events (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          live_id TEXT,
          user_id TEXT NOT NULL,
          event_type TEXT NOT NULL,
          event_name TEXT NOT NULL,
          event_time TEXT,
          value INTEGER NOT NULL DEFAULT 0,
          source_field TEXT,
          raw_json TEXT,
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          FOREIGN KEY(live_id) REFERENCES lives(live_id),
          FOREIGN KEY(user_id) REFERENCES users(user_id)
        );

        CREATE INDEX IF NOT EXISTS idx_users_registered ON users(registered_at);
        CREATE INDEX IF NOT EXISTS idx_behaviors_user ON live_user_behaviors(user_id);
        CREATE INDEX IF NOT EXISTS idx_behaviors_live ON live_user_behaviors(live_id);
        CREATE INDEX IF NOT EXISTS idx_events_user ON user_events(user_id);
        CREATE INDEX IF NOT EXISTS idx_events_live ON user_events(live_id);
        CREATE INDEX IF NOT EXISTS idx_events_type ON user_events(event_type);
        """
    )
    ensure_column(conn, "users", "is_shill", "INTEGER NOT NULL DEFAULT 0")
    ensure_column(conn, "users", "shill_reason", "TEXT")
    ensure_column(conn, "users", "shill_marked_at", "TEXT")
    ensure_column(conn, "users", "shill_manual_override", "INTEGER NOT NULL DEFAULT 0")
    conn.commit()


def ensure_column(conn, table, column, definition):
    columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def table_counts(conn, tables=DATA_TABLES):
    return {
        table: conn.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()["count"]
        for table in tables
    }


def backup_database_file(path=DB_PATH, backup_dir=BACKUP_DIR):
    source_path = Path(path)
    if not source_path.exists():
        return ""
    backup_path = Path(backup_dir) / f"{source_path.stem}_{datetime.now():%Y%m%d_%H%M%S}.db"
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(source_path)
    target = sqlite3.connect(backup_path)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return str(backup_path)


def clear_data_tables(conn):
    before = table_counts(conn)
    for table in DATA_TABLES:
        conn.execute(f"DELETE FROM {table}")
    conn.commit()
    after = table_counts(conn)
    return {"deleted": before, "remaining": after}


def row_to_dict(row):
    return dict(row) if row is not None else None
