import sqlite3
import sys
from datetime import datetime
from pathlib import Path
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import database
import init_db
from agent import alerts as agent_alerts
from agent import config as agent_config
from agent import db as agent_db


@pytest.fixture()
def alert_env(tmp_path, monkeypatch):
    """Menyiapkan smartpos.db dan agent_log.db terisolasi untuk pengujian rekap berkala."""
    db_dir = tmp_path / "database"
    pos_db_path = db_dir / "smartpos.db"
    log_db_path = db_dir / "agent_log.db"

    monkeypatch.setattr(database, "DATABASE_DIR", db_dir)
    monkeypatch.setattr(database, "DATABASE_PATH", pos_db_path)
    monkeypatch.setattr(init_db, "DATABASE_DIR", db_dir)
    monkeypatch.setattr(init_db, "DATABASE_PATH", pos_db_path)
    monkeypatch.setattr(agent_db, "AGENT_LOG_DB_PATH", log_db_path)

    init_db.initialize_database()
    agent_db.init_agent_db()

    cfg = agent_config.AgentConfig(
        api_key="",
        base_url="https://example.com",
        model="gemini-4-hydrogen",
        timeout=10,
        telegram_bot_token="dummy-bot-token",
        telegram_chat_id="123456789",
        alert_interval_hours=2,
        alert_start_hour=8,
        alert_end_hour=21,
    )
    return cfg, pos_db_path, log_db_path


def test_alert_outside_operational_hours(alert_env, monkeypatch):
    """Rekap tidak dikirim di luar jam operasional (mis. pukul 06:00 atau 22:00)."""
    cfg, _, _ = alert_env
    sent = []
    monkeypatch.setattr(agent_alerts, "_send_telegram_message", lambda *a, **kw: sent.append(a))

    monkeypatch.setattr(agent_alerts, "current_time", lambda: datetime(2026, 12, 7, 6, 30, 0))
    assert agent_alerts.run_alert_check(is_startup=True, cfg=cfg) == "outside_hours"

    monkeypatch.setattr(agent_alerts, "current_time", lambda: datetime(2026, 12, 7, 22, 0, 0))
    assert agent_alerts.run_alert_check(is_startup=False, cfg=cfg) == "outside_hours"
    assert sent == []


def test_alert_startup_cooldown_30_minutes_and_interval_2_hours(alert_env, monkeypatch):
    """Saat app start: kirim jika > 30 menit; putaran biasa: kirim jika >= 2 jam."""
    cfg, _, log_db_path = alert_env
    sent = []
    monkeypatch.setattr(agent_alerts, "_send_telegram_message", lambda *a, **kw: sent.append(a[2]))

    # 09:00: belum pernah kirim -> startup mengirim
    monkeypatch.setattr(agent_alerts, "current_time", lambda: datetime(2026, 12, 7, 9, 0, 0))
    assert agent_alerts.run_alert_check(is_startup=True, cfg=cfg) == "sent"
    assert len(sent) == 1
    assert "Keripik Kentang" in sent[0]

    # 09:20 (20 menit kemudian): restart app -> ditolak cooldown 30 menit
    monkeypatch.setattr(agent_alerts, "current_time", lambda: datetime(2026, 12, 7, 9, 20, 0))
    assert agent_alerts.run_alert_check(is_startup=True, cfg=cfg) == "cooldown"

    # 09:35 (35 menit kemudian): restart app -> lewat 30 menit -> kirim lagi
    monkeypatch.setattr(agent_alerts, "current_time", lambda: datetime(2026, 12, 7, 9, 35, 0))
    assert agent_alerts.run_alert_check(is_startup=True, cfg=cfg) == "sent"
    assert len(sent) == 2

    # 10:35 (1 jam kemudian): putaran berkala -> belum 2 jam -> cooldown
    monkeypatch.setattr(agent_alerts, "current_time", lambda: datetime(2026, 12, 7, 10, 35, 0))
    assert agent_alerts.run_alert_check(is_startup=False, cfg=cfg) == "cooldown"

    # 11:35 (2 jam kemudian): putaran berkala -> sudah 2 jam -> kirim
    monkeypatch.setattr(agent_alerts, "current_time", lambda: datetime(2026, 12, 7, 11, 35, 0))
    assert agent_alerts.run_alert_check(is_startup=False, cfg=cfg) == "sent"
    assert len(sent) == 3

    # Verifikasi waktu tersimpan di rekap_state
    conn = sqlite3.connect(log_db_path)
    last_sent = conn.execute("SELECT last_sent_at FROM rekap_state WHERE id = 1").fetchone()[0]
    conn.close()
    assert last_sent == "2026-12-07 11:35:00"


def test_alert_skipped_when_no_low_stock(alert_env, monkeypatch):
    """Jika semua stok > 5, rekap tidak dikirim meski dalam jam operasional."""
    cfg, pos_db_path, _ = alert_env
    conn = sqlite3.connect(pos_db_path)
    conn.execute("UPDATE produk SET stok = 20 WHERE stok <= 5")
    conn.commit()
    conn.close()

    sent = []
    monkeypatch.setattr(agent_alerts, "_send_telegram_message", lambda *a, **kw: sent.append(a))
    monkeypatch.setattr(agent_alerts, "current_time", lambda: datetime(2026, 12, 7, 10, 0, 0))

    assert agent_alerts.run_alert_check(is_startup=True, cfg=cfg) == "no_low_stock"
    assert sent == []


def test_alert_telegram_error_does_not_crash_worker(alert_env, monkeypatch):
    """Error pengiriman Telegram dicatat ke agent_logs dan tidak menghentikan thread daemon."""
    cfg, _, log_db_path = alert_env
    monkeypatch.setattr(agent_alerts, "current_time", lambda: datetime(2026, 12, 7, 12, 0, 0))
    monkeypatch.setattr(
        agent_alerts,
        "_send_telegram_message",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("Timeout Telegram")),
    )

    assert agent_alerts.run_alert_check(is_startup=True, cfg=cfg) == "error"

    conn = sqlite3.connect(log_db_path)
    log_row = conn.execute("SELECT action, status, response_preview FROM agent_logs ORDER BY id DESC LIMIT 1").fetchone()
    state_row = conn.execute("SELECT last_sent_at FROM rekap_state WHERE id = 1").fetchone()
    conn.close()

    assert log_row == ("alert_rekap", "error", "Timeout Telegram")
    assert state_row is None  # Tidak menandai terkirim jika gagal


def test_alert_worker_starts_once_and_stops_cleanly(alert_env, monkeypatch):
    """Thread daemon hanya berjalan satu kali (double-start guard) dan berhenti bersih."""
    monkeypatch.setattr(agent_alerts, "CHECK_INTERVAL_SECONDS", 60)
    monkeypatch.setattr(agent_alerts, "run_alert_check", lambda is_startup=False: "no_telegram")

    try:
        assert agent_alerts.start_alert_worker() is True
        assert agent_alerts.start_alert_worker() is False  # Tidak membuat thread ganda
    finally:
        agent_alerts.stop_alert_worker()
