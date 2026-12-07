"""Koneksi database read-only untuk SmartPOS dan koneksi terpisah untuk agent_log.db."""
import sqlite3
from pathlib import Path
import database

AGENT_LOG_DB_PATH = database.DATABASE_DIR / "agent_log.db"


def get_readonly_pos_connection() -> sqlite3.Connection:
    """Membuka koneksi ke database utama SmartPOS dalam mode read-only (?mode=ro)."""
    db_path = Path(database.DATABASE_PATH)
    if not db_path.exists():
        raise FileNotFoundError("Database utama belum dibuat. Jalankan init_db.py terlebih dahulu.")
    # Menggunakan URI mode=ro agar SQLite menolak segala operasi tulis (INSERT/UPDATE/DELETE)
    uri = f"file:{db_path.as_posix()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def init_agent_db() -> None:
    """Membuat tabel log dan cache ringkasan di agent_log.db secara idempotent."""
    database.DATABASE_DIR.mkdir(exist_ok=True)
    connection = sqlite3.connect(AGENT_LOG_DB_PATH)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            action TEXT NOT NULL,
            prompt_or_date TEXT NOT NULL,
            status TEXT NOT NULL,
            response_preview TEXT
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS ringkasan_cache (
            tanggal TEXT PRIMARY KEY,
            summary_text TEXT NOT NULL,
            model TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS rekap_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            last_sent_at TEXT,
            last_status TEXT,
            last_message TEXT
        )
        """
    )
    connection.commit()
    connection.close()


def get_agent_log_connection() -> sqlite3.Connection:
    """Membuka koneksi ke database terpisah agent_log.db."""
    init_agent_db()
    connection = sqlite3.connect(AGENT_LOG_DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection
