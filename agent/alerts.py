"""Worker rekap berkala stok menipis dan pengiriman notifikasi ke Telegram."""
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from agent.config import AgentConfig, load_agent_config
from agent.db import get_agent_log_connection, get_readonly_pos_connection

LOW_STOCK_THRESHOLD = 5
STARTUP_COOLDOWN_MINUTES = 30
CHECK_INTERVAL_SECONDS = 60

_worker_lock = threading.Lock()
_worker_thread: threading.Thread | None = None
_stop_event = threading.Event()


def current_time() -> datetime:
    """Fungsi waktu terpusat agar mudah di-mock saat pengujian tanpa menunggu."""
    return datetime.now()


def _send_telegram_message(bot_token: str, chat_id: str, text: str, timeout: int = 15) -> None:
    """Mengirim pesan teks ke Telegram Bot API memakai urllib.request."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "SmartPOS/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if not data.get("ok"):
                raise RuntimeError(f"Telegram API gagal: {data}")
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="ignore")[:200]
        raise RuntimeError(f"Telegram HTTP {err.code}: {detail}") from err


def _log_alert_activity(status: str, message: str, now_str: str) -> None:
    """Mencatat aktivitas rekap berkala ke tabel agent_logs di agent_log.db."""
    conn = get_agent_log_connection()
    try:
        conn.execute(
            "INSERT INTO agent_logs (created_at, action, prompt_or_date, status, response_preview) "
            "VALUES (?, ?, ?, ?, ?)",
            (now_str, "alert_rekap", now_str[:10], status, message[:300]),
        )
        conn.commit()
    finally:
        conn.close()


def _format_rekap_message(low_items: list, now: datetime) -> str:
    """Menyusun teks rekap produk menipis/habis untuk dikirim ke Telegram."""
    lines = [f"[SmartPOS] Rekap Stok Menipis ({now:%Y-%m-%d %H:%M})"]
    for item in low_items:
        status_label = "HABIS" if item["stok"] == 0 else f"sisa {item['stok']}"
        lines.append(f"- {item['kode_produk']} {item['nama_produk']} ({status_label})")
    return "\n".join(lines)


def run_alert_check(is_startup: bool = False, cfg: AgentConfig | None = None) -> str:
    """
    Menjalankan satu putaran pengecekan rekap stok menipis.
    Setiap putaran membuka koneksi SQLite sendiri agar aman di thread.
    Mengembalikan status singkat: 'sent', 'outside_hours', 'cooldown', 'no_low_stock', 'no_telegram', atau 'error'.
    """
    active_cfg = cfg or load_agent_config()
    now = current_time()
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")

    # 1. Cek jam operasional (ALERT_START_HOUR..ALERT_END_HOUR)
    if not (active_cfg.alert_start_hour <= now.hour <= active_cfg.alert_end_hour):
        return "outside_hours"

    # 2. Baca waktu pengiriman terakhir dari agent_log.db
    log_conn = get_agent_log_connection()
    try:
        state = log_conn.execute(
            "SELECT last_sent_at FROM rekap_state WHERE id = 1"
        ).fetchone()
    finally:
        log_conn.close()

    if state and state["last_sent_at"]:
        last_sent = datetime.strptime(state["last_sent_at"], "%Y-%m-%d %H:%M:%S")
        elapsed = now - last_sent
        if is_startup:
            if elapsed <= timedelta(minutes=STARTUP_COOLDOWN_MINUTES):
                return "cooldown"
        else:
            if elapsed < timedelta(hours=active_cfg.alert_interval_hours):
                return "cooldown"

    # 3. Baca produk stok menipis atau habis dari database utama (mode read-only)
    pos_conn = get_readonly_pos_connection()
    try:
        low_items = pos_conn.execute(
            "SELECT kode_produk, nama_produk, stok FROM produk "
            "WHERE stok <= ? ORDER BY stok ASC, nama_produk ASC",
            (LOW_STOCK_THRESHOLD,),
        ).fetchall()
    finally:
        pos_conn.close()

    if not low_items:
        return "no_low_stock"

    # 4. Lewati pengiriman jika token/chat_id Telegram belum dikonfigurasi
    if not active_cfg.has_telegram:
        return "no_telegram"

    # 5. Kirim ke Telegram; error tidak boleh menghentikan thread
    message_text = _format_rekap_message(low_items, now)
    try:
        _send_telegram_message(
            active_cfg.telegram_bot_token,
            active_cfg.telegram_chat_id,
            message_text,
            timeout=min(active_cfg.timeout, 15),
        )
        log_conn = get_agent_log_connection()
        try:
            # Perbarui waktu rekap terakhir hanya jika pengiriman berhasil
            log_conn.execute(
                "INSERT OR REPLACE INTO rekap_state (id, last_sent_at, last_status, last_message) "
                "VALUES (1, ?, ?, ?)",
                (now_str, "sent", message_text[:300]),
            )
            log_conn.commit()
        finally:
            log_conn.close()
        _log_alert_activity("sent", message_text, now_str)
        return "sent"
    except Exception as err:
        _log_alert_activity("error", str(err), now_str)
        return "error"


def _worker_loop() -> None:
    """Loop thread daemon: cek saat start (>30 menit), lalu bangun tiap 60 detik."""
    try:
        run_alert_check(is_startup=True)
    except Exception:
        pass

    while not _stop_event.wait(CHECK_INTERVAL_SECONDS):
        try:
            run_alert_check(is_startup=False)
        except Exception:
            # Error tak terduga tidak boleh menghentikan thread daemon
            pass


def start_alert_worker() -> bool:
    """Memulai thread daemon rekap berkala sekali saja."""
    global _worker_thread
    with _worker_lock:
        if _worker_thread is not None and _worker_thread.is_alive():
            return False
        _stop_event.clear()
        _worker_thread = threading.Thread(
            target=_worker_loop,
            name="smartpos-alert-worker",
            daemon=True,
        )
        _worker_thread.start()
        return True


def stop_alert_worker() -> None:
    """Menghentikan thread worker secara bersih (berguna untuk pengujian)."""
    global _worker_thread
    with _worker_lock:
        _stop_event.set()
        if _worker_thread is not None:
            _worker_thread.join(timeout=2)
            _worker_thread = None
