import sqlite3
import sys
from pathlib import Path
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import database
import init_db
from agent import config as agent_config
from agent import db as agent_db
from agent import service as agent_service
from agent import tools as agent_tools


def test_config_without_env_file(tmp_path, monkeypatch):
    """Aplikasi tetap aman jika .env tidak ada dan env var LLM_API_KEY kosong."""
    for var in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_TIMEOUT"):
        monkeypatch.delenv(var, raising=False)

    cfg = agent_config.load_agent_config(env_path=tmp_path / ".env.tidak_ada")
    assert cfg.is_configured is False
    assert cfg.model == agent_config.DEFAULT_MODEL
    assert cfg.timeout == agent_config.DEFAULT_TIMEOUT


def test_config_reads_temp_env_file(tmp_path, monkeypatch):
    """Konfigurasi LLM terbaca dengan benar dari file .env."""
    for var in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_TIMEOUT"):
        monkeypatch.delenv(var, raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text(
        'LLM_API_KEY="dummy-test-key"\n'
        "LLM_BASE_URL=https://example.com/v1/chat/completions\n"
        "LLM_MODEL=gemini-4-hydrogen\n"
        "LLM_TIMEOUT=15\n",
        encoding="utf-8",
    )
    cfg = agent_config.load_agent_config(env_path=env_file)
    assert cfg.is_configured is True
    assert cfg.api_key == "dummy-test-key"
    assert cfg.base_url == "https://example.com/v1/chat/completions"
    assert cfg.model == "gemini-4-hydrogen"
    assert cfg.timeout == 15


def test_readonly_pos_connection_blocks_writes(tmp_path, monkeypatch):
    """Koneksi agent ke smartpos.db harus read-only dan menolak operasi INSERT/UPDATE."""
    db_dir = tmp_path / "database"
    db_path = db_dir / "smartpos.db"
    monkeypatch.setattr(database, "DATABASE_DIR", db_dir)
    monkeypatch.setattr(database, "DATABASE_PATH", db_path)
    monkeypatch.setattr(init_db, "DATABASE_DIR", db_dir)
    monkeypatch.setattr(init_db, "DATABASE_PATH", db_path)

    init_db.initialize_database()
    ro_conn = agent_db.get_readonly_pos_connection()
    try:
        count = ro_conn.execute("SELECT COUNT(*) FROM produk").fetchone()[0]
        assert count == len(init_db.PRODUCTS)
        with pytest.raises(sqlite3.OperationalError):
            ro_conn.execute("INSERT INTO kategori (nama_kategori) VALUES (?)", ("Ilegal",))
    finally:
        ro_conn.close()


def test_agent_log_db_initialized_separately(tmp_path, monkeypatch):
    """Database agent_log.db terpisah dari smartpos.db dan memiliki tabel log serta cache."""
    db_dir = tmp_path / "database"
    log_db_path = db_dir / "agent_log.db"
    monkeypatch.setattr(database, "DATABASE_DIR", db_dir)
    monkeypatch.setattr(agent_db, "AGENT_LOG_DB_PATH", log_db_path)

    conn = agent_db.get_agent_log_connection()
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"agent_logs", "ringkasan_cache"}.issubset(tables)
        assert log_db_path.exists()
    finally:
        conn.close()


@pytest.fixture()
def seeded_pos_db(tmp_path, monkeypatch):
    """Menyiapkan database smartpos terisolasi dengan beberapa data transaksi contoh."""
    db_dir = tmp_path / "database"
    db_path = db_dir / "smartpos.db"
    monkeypatch.setattr(database, "DATABASE_DIR", db_dir)
    monkeypatch.setattr(database, "DATABASE_PATH", db_path)
    monkeypatch.setattr(init_db, "DATABASE_DIR", db_dir)
    monkeypatch.setattr(init_db, "DATABASE_PATH", db_path)
    init_db.initialize_database()

    conn = sqlite3.connect(db_path)
    p1 = conn.execute("SELECT id, nama_produk, harga FROM produk WHERE kode_produk='PRD001'").fetchone()
    p2 = conn.execute("SELECT id, nama_produk, harga FROM produk WHERE kode_produk='PRD003'").fetchone()

    # Transaksi hari 2026-12-01
    cur1 = conn.execute(
        "INSERT INTO transaksi (kode_transaksi, tanggal_transaksi, diskon, total_harga, jumlah_bayar, kembalian) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("TRX-T1", "2026-12-01 10:00:00", 2000, 38000, 50000, 12000),
    )
    conn.execute(
        "INSERT INTO detail_transaksi (transaksi_id, produk_id, nama_produk, harga_satuan, jumlah, subtotal) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (cur1.lastrowid, p1[0], p1[1], p1[2], 2, p1[2] * 2),
    )
    conn.execute(
        "INSERT INTO detail_transaksi (transaksi_id, produk_id, nama_produk, harga_satuan, jumlah, subtotal) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (cur1.lastrowid, p2[0], p2[1], p2[2], 2, p2[2] * 2),
    )

    # Transaksi hari 2026-12-02
    cur2 = conn.execute(
        "INSERT INTO transaksi (kode_transaksi, tanggal_transaksi, diskon, total_harga, jumlah_bayar, kembalian) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("TRX-T2", "2026-12-02 11:00:00", 0, 15000, 20000, 5000),
    )
    conn.execute(
        "INSERT INTO detail_transaksi (transaksi_id, produk_id, nama_produk, harga_satuan, jumlah, subtotal) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (cur2.lastrowid, p1[0], p1[1], p1[2], 1, p1[2]),
    )
    conn.commit()
    conn.close()
    return db_path


def test_tools_ringkasan_dan_perbandingan(seeded_pos_db):
    """Tool ringkasan harian dan perbandingan omzet menghitung angka akurat dari SQLite."""
    ringkasan = agent_tools.get_ringkasan_harian("2026-12-01")
    assert ringkasan["jumlah_transaksi"] == 1
    assert ringkasan["total_pendapatan"] == 38000
    assert ringkasan["total_diskon"] == 2000
    assert len(ringkasan["produk_teratas"]) == 2

    banding = agent_tools.get_perbandingan_omzet("2026-12-02", "2026-12-01")
    assert banding["selisih_omzet"] == 15000 - 38000


def test_tools_terlaris_stok_dan_cari(seeded_pos_db):
    """Tool produk terlaris, stok rendah, dan cari produk bekerja dengan benar."""
    terlaris = agent_tools.get_produk_terlaris("2026-12-01", "2026-12-02", limit=5)
    assert terlaris["produk"][0]["nama_produk"] == "Kopi Susu"
    assert terlaris["produk"][0]["total_terjual"] == 3

    stok = agent_tools.get_stok_rendah(5)
    assert any(p["kode_produk"] == "PRD015" for p in stok["produk"])

    cari = agent_tools.cari_produk("Americano")
    assert cari["jumlah"] == 1
    assert cari["hasil"][0]["kode_produk"] == "PRD002"


def test_tools_validation_and_whitelist(seeded_pos_db):
    """Validasi tanggal, rentang limit, dan whitelist tool menolak input tidak valid."""
    res_bad_date = agent_tools.execute_tool("get_ringkasan_harian", {"tanggal": "01-12-2026"})
    assert "error" in res_bad_date

    res_bad_limit = agent_tools.execute_tool(
        "get_produk_terlaris",
        {"tanggal_mulai": "2026-12-01", "tanggal_selesai": "2026-12-02", "limit": 999},
    )
    assert "error" in res_bad_limit

    res_unknown = agent_tools.execute_tool("drop_all_tables", {})
    assert "tidak terdaftar" in res_unknown["error"]


def test_ask_assistant_without_api_key(tmp_path, monkeypatch):
    """Tanpa API key, ask_assistant tidak crash dan mengembalikan status belum dikonfigurasi."""
    log_db_path = tmp_path / "database" / "agent_log.db"
    monkeypatch.setattr(database, "DATABASE_DIR", tmp_path / "database")
    monkeypatch.setattr(agent_db, "AGENT_LOG_DB_PATH", log_db_path)

    cfg = agent_config.AgentConfig(api_key="", base_url="https://example.com", model="gemini-4-hydrogen", timeout=10)
    res = agent_service.ask_assistant("Produk apa paling laku?", cfg=cfg)
    assert res["ok"] is False
    assert res["configured"] is False
    assert "belum dikonfigurasi" in res["answer"].lower()


def test_ask_assistant_with_mocked_tool_loop(seeded_pos_db, tmp_path, monkeypatch):
    """ask_assistant memanggil tool read-only via mock LLM dan mencatat log ke agent_log.db."""
    log_db_path = tmp_path / "database" / "agent_log.db"
    monkeypatch.setattr(database, "DATABASE_DIR", tmp_path / "database")
    monkeypatch.setattr(agent_db, "AGENT_LOG_DB_PATH", log_db_path)

    calls = iter([
        {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "get_ringkasan_harian",
                                    "arguments": '{"tanggal": "2026-12-01"}',
                                },
                            }
                        ],
                    }
                }
            ]
        },
        {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "Pada 2026-12-01 terdapat 1 transaksi dengan omzet Rp38.000.",
                    }
                }
            ]
        },
    ])
    monkeypatch.setattr(agent_service, "_post_chat_completions", lambda cfg, payload: next(calls))

    cfg = agent_config.AgentConfig(api_key="dummy-key", base_url="https://example.com", model="gemini-4-hydrogen", timeout=10)
    res = agent_service.ask_assistant("Berapa omzet tanggal 2026-12-01?", cfg=cfg)
    assert res["ok"] is True
    assert "Rp38.000" in res["answer"]
    assert res["tool_calls_used"] == ["get_ringkasan_harian"]

    conn = agent_db.get_agent_log_connection()
    logs = conn.execute("SELECT action, status FROM agent_logs").fetchall()
    conn.close()
    assert len(logs) == 1
    assert logs[0]["action"] == "ask"
    assert logs[0]["status"] == "success"


def test_daily_summary_cache_hit_and_refresh(seeded_pos_db, tmp_path, monkeypatch):
    """Ringkasan harian di-cache per tanggal dan hanya memanggil LLM ulang jika force_refresh=True."""
    log_db_path = tmp_path / "database" / "agent_log.db"
    monkeypatch.setattr(database, "DATABASE_DIR", tmp_path / "database")
    monkeypatch.setattr(agent_db, "AGENT_LOG_DB_PATH", log_db_path)

    call_count = {"n": 0}

    def fake_llm(cfg, payload):
        call_count["n"] += 1
        return {"choices": [{"message": {"content": f"Ringkasan ke-{call_count['n']} untuk 2026-12-01."}}]}

    monkeypatch.setattr(agent_service, "_post_chat_completions", fake_llm)
    cfg = agent_config.AgentConfig(api_key="dummy-key", base_url="https://example.com", model="gemini-4-hydrogen", timeout=10)

    first = agent_service.generate_daily_summary("2026-12-01", force_refresh=False, cfg=cfg)
    assert first["ok"] is True
    assert first["cached"] is False
    assert call_count["n"] == 1

    second = agent_service.generate_daily_summary("2026-12-01", force_refresh=False, cfg=cfg)
    assert second["ok"] is True
    assert second["cached"] is True
    assert second["summary"] == first["summary"]
    assert call_count["n"] == 1  # Tidak memanggil LLM lagi

    refreshed = agent_service.generate_daily_summary("2026-12-01", force_refresh=True, cfg=cfg)
    assert refreshed["ok"] is True
    assert refreshed["cached"] is False
    assert call_count["n"] == 2


def test_flask_asisten_and_ringkasan_routes_without_key(seeded_pos_db, tmp_path, monkeypatch):
    """Halaman /asisten dan /transaksi/ringkasan tetap berjalan normal tanpa API key."""
    import app as smartpos_app

    log_db_path = tmp_path / "database" / "agent_log.db"
    monkeypatch.setattr(agent_db, "AGENT_LOG_DB_PATH", log_db_path)
    monkeypatch.setattr(smartpos_app, "DATABASE_PATH", seeded_pos_db)
    for var in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_TIMEOUT"):
        monkeypatch.delenv(var, raising=False)
    empty_cfg = agent_config.AgentConfig(
        api_key="", base_url="https://example.com", model="gemini-4-hydrogen", timeout=10
    )
    monkeypatch.setattr(agent_config, "load_agent_config", lambda env_path=None: empty_cfg)
    monkeypatch.setattr(smartpos_app, "load_agent_config", lambda env_path=None: empty_cfg)

    smartpos_app.app.config["TESTING"] = True
    client = smartpos_app.app.test_client()

    res_get = client.get("/asisten")
    assert res_get.status_code == 200
    assert b"Asisten AI belum dikonfigurasi" in res_get.data

    res_post = client.post("/asisten", data={"pertanyaan": "Produk apa paling laku?"})
    assert res_post.status_code == 200
    assert b"belum dikonfigurasi" in res_post.data

    res_trx = client.get("/transaksi")
    assert res_trx.status_code == 200
    assert b"Ringkasan Harian AI" in res_trx.data


def test_post_chat_completions_retries_on_503(monkeypatch):
    """_post_chat_completions mencoba ulang otomatis saat mendapat HTTP 503 sementara."""
    import io
    import urllib.error
    import urllib.request

    attempts = {"count": 0}

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"choices": [{"message": {"content": "OK"}}]}'

    def fake_urlopen(req, timeout=30):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise urllib.error.HTTPError(
                req.full_url, 503, "Service Unavailable", {}, io.BytesIO(b"busy")
            )
        return FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(agent_service.time, "sleep", lambda s: None)

    cfg = agent_config.AgentConfig(api_key="dummy", base_url="https://example.com", model="gemini-4-hydrogen", timeout=10)
    res = agent_service._post_chat_completions(cfg, {"messages": []})
    assert res["choices"][0]["message"]["content"] == "OK"
    assert attempts["count"] == 2


def test_post_chat_completions_uses_groq_fallback_on_primary_failure(monkeypatch):
    """Jika model utama gagal (mis. HTTP 503), _post_chat_completions otomatis fallback ke Groq."""
    import io
    import json as json_mod
    import urllib.error
    import urllib.request

    called_urls = []
    called_models = []

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"choices": [{"message": {"content": "OK from fallback"}}]}'

    def fake_urlopen(req, timeout=30):
        called_urls.append(req.full_url)
        body = json_mod.loads(req.data.decode("utf-8"))
        called_models.append(body.get("model"))
        if "generativelanguage.googleapis.com" in req.full_url:
            raise urllib.error.HTTPError(
                req.full_url, 503, "Service Unavailable", {}, io.BytesIO(b"busy")
            )
        return FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(agent_service.time, "sleep", lambda s: None)

    cfg = agent_config.AgentConfig(
        api_key="dummy-gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        model="gemini-4-hydrogen",
        timeout=10,
        fallback_api_key="dummy-groq",
        fallback_base_url="https://api.groq.com/openai/v1/chat/completions",
        fallback_model="openai/gpt-oss-120b",
    )
    res = agent_service._post_chat_completions(cfg, {"model": cfg.model, "messages": []})
    assert res["choices"][0]["message"]["content"] == "OK from fallback"
    assert "https://api.groq.com/openai/v1/chat/completions" in called_urls
    assert "openai/gpt-oss-120b" in called_models


def test_post_chat_completions_uses_groq_fallback_on_timeout(monkeypatch):
    """Jika model utama timeout (TimeoutError), _post_chat_completions otomatis fallback ke Groq."""
    import urllib.request

    called_urls = []

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"choices": [{"message": {"content": "OK after timeout fallback"}}]}'

    def fake_urlopen(req, timeout=30):
        called_urls.append(req.full_url)
        if "generativelanguage.googleapis.com" in req.full_url:
            raise TimeoutError("The read operation timed out")
        return FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    cfg = agent_config.AgentConfig(
        api_key="dummy-gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        model="gemini-4-hydrogen",
        timeout=10,
        fallback_api_key="dummy-groq",
        fallback_base_url="https://api.groq.com/openai/v1/chat/completions",
        fallback_model="openai/gpt-oss-120b",
    )
    res = agent_service._post_chat_completions(cfg, {"model": cfg.model, "messages": []})
    assert res["choices"][0]["message"]["content"] == "OK after timeout fallback"
    assert "https://api.groq.com/openai/v1/chat/completions" in called_urls


def test_tools_exclude_cancelled_transactions(seeded_pos_db):
    """Tool AI read-only harus mengecualikan transaksi berstatus dibatalkan dari omzet & produk terlaris."""
    conn = sqlite3.connect(seeded_pos_db)
    conn.execute("UPDATE transaksi SET status = 'dibatalkan' WHERE kode_transaksi = 'TRX-T1'")
    conn.commit()
    conn.close()

    ringkasan = agent_tools.get_ringkasan_harian("2026-12-01")
    assert ringkasan["jumlah_transaksi"] == 0
    assert ringkasan["total_pendapatan"] == 0
    assert ringkasan["produk_teratas"] == []

    terlaris = agent_tools.get_produk_terlaris("2026-12-01", "2026-12-01", limit=5)
    assert terlaris["produk"] == []

    banding = agent_tools.get_perbandingan_omzet("2026-12-02", "2026-12-01")
    assert banding["tanggal_pembanding"]["jumlah_transaksi"] == 0
    assert banding["tanggal_pembanding"]["total_pendapatan"] == 0
