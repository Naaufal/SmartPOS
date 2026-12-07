"""Layanan orkestrasi asisten AI (tanya-jawab & ringkasan harian ter-cache)."""
import json
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from typing import Any
from agent.config import AgentConfig, load_agent_config
from agent.db import get_agent_log_connection
from agent.tools import (
    TOOL_DEFINITIONS,
    _validate_date,
    execute_tool,
    get_ringkasan_harian,
    get_stok_rendah,
)


def _send_chat_request(
    base_url: str,
    api_key: str,
    payload: dict[str, Any],
    timeout: int,
    max_attempts: int = 2,
) -> dict[str, Any]:
    """Mengirim request POST JSON ke endpoint Chat Completions-compatible memakai stdlib."""
    data = json.dumps(payload).encode("utf-8")

    for attempt in range(1, max_attempts + 1):
        req = urllib.request.Request(
            base_url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "SmartPOS/1.0",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", errors="ignore")[:200]
            # Coba ulang otomatis jika server LLM sementara sibuk (429 / 503)
            if err.code in (429, 503) and attempt < max_attempts:
                time.sleep(1.0 * attempt)
                continue
            if err.code in (429, 503):
                raise RuntimeError(
                    f"Layanan AI sedang sibuk (HTTP {err.code}). Silakan coba lagi beberapa saat atau ubah LLM_MODEL di .env."
                ) from err
            raise RuntimeError(f"HTTP {err.code} dari layanan LLM: {detail}") from err
        except urllib.error.URLError as err:
            raise RuntimeError(f"Gagal menghubungi layanan LLM: {err.reason}") from err
        except (TimeoutError, socket.timeout) as err:
            raise RuntimeError(f"Waktu tunggu layanan LLM habis (timeout {timeout} detik).") from err


def _post_chat_completions(cfg: AgentConfig, payload: dict[str, Any]) -> dict[str, Any]:
    """Memanggil model utama, lalu otomatis fallback ke Groq jika model utama gagal."""
    if cfg.has_primary:
        try:
            return _send_chat_request(cfg.base_url, cfg.api_key, payload, cfg.timeout)
        except RuntimeError as primary_err:
            if not cfg.has_fallback:
                raise primary_err
            # Jika model utama gagal (mis. 503/429/error), gunakan fallback Groq
            fallback_payload = dict(payload)
            fallback_payload["model"] = cfg.fallback_model
            return _send_chat_request(
                cfg.fallback_base_url,
                cfg.fallback_api_key,
                fallback_payload,
                cfg.timeout,
            )

    if cfg.has_fallback:
        fallback_payload = dict(payload)
        fallback_payload["model"] = cfg.fallback_model
        return _send_chat_request(
            cfg.fallback_base_url,
            cfg.fallback_api_key,
            fallback_payload,
            cfg.timeout,
        )

    raise RuntimeError("API key LLM belum dikonfigurasi.")


def _log_agent(action: str, prompt_or_date: str, status: str, response_preview: str = "") -> None:
    """Mencatat aktivitas asisten ke database terpisah agent_log.db."""
    conn = get_agent_log_connection()
    try:
        conn.execute(
            "INSERT INTO agent_logs (created_at, action, prompt_or_date, status, response_preview) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                action,
                prompt_or_date[:200],
                status,
                response_preview[:300],
            ),
        )
        conn.commit()
    finally:
        conn.close()


def ask_assistant(question: str, cfg: AgentConfig | None = None) -> dict[str, Any]:
    """Menjawab pertanyaan admin dengan memanggil tool read-only (tanpa text-to-SQL)."""
    cleaned = (question or "").strip()
    if not cleaned:
        return {
            "ok": False,
            "configured": True,
            "answer": "Pertanyaan tidak boleh kosong.",
            "tool_calls_used": [],
        }

    active_cfg = cfg or load_agent_config()
    if not active_cfg.is_configured:
        _log_agent("ask", cleaned, "not_configured", "API key belum dikonfigurasi")
        return {
            "ok": False,
            "configured": False,
            "answer": "Asisten AI belum dikonfigurasi. Tambahkan LLM_API_KEY pada file .env untuk menggunakan fitur ini.",
            "tool_calls_used": [],
        }

    today = datetime.now().date()
    yesterday = today - timedelta(days=1)
    week_start = today - timedelta(days=6)

    system_prompt = (
        "Kamu adalah asisten admin SmartPOS. Jawab dalam Bahasa Indonesia yang ringkas, jelas, dan akurat. "
        f"Tanggal hari ini: {today:%Y-%m-%d}, kemarin: {yesterday:%Y-%m-%d}, awal 7 hari terakhir: {week_start:%Y-%m-%d}. "
        "Kamu DILARANG mengarang angka atau menghitung sendiri tanpa data. "
        "Selalu gunakan tool read-only yang tersedia untuk mengambil data penjualan, produk, dan stok. "
        "Format nominal uang dalam Rupiah (contoh: Rp25.000)."
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": cleaned},
    ]
    tool_calls_used: list[str] = []

    try:
        for _ in range(4):
            resp = _post_chat_completions(
                active_cfg,
                {
                    "model": active_cfg.model,
                    "messages": messages,
                    "tools": TOOL_DEFINITIONS,
                    "temperature": 0.2,
                },
            )
            message = resp["choices"][0]["message"]
            tool_calls = message.get("tool_calls") or []

            if not tool_calls:
                answer = (message.get("content") or "").strip()
                if not answer:
                    answer = "Maaf, asisten tidak menghasilkan jawaban."
                _log_agent("ask", cleaned, "success", answer)
                return {
                    "ok": True,
                    "configured": True,
                    "answer": answer,
                    "tool_calls_used": tool_calls_used,
                }

            messages.append(message)
            for tc in tool_calls:
                fn_info = tc.get("function", {})
                fn_name = fn_info.get("name", "")
                raw_args = fn_info.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    parsed_args = {}
                result = execute_tool(fn_name, parsed_args)
                tool_calls_used.append(fn_name)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", fn_name),
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

        raise RuntimeError("Batas pemanggilan tool tercapai tanpa jawaban akhir.")
    except Exception as err:
        _log_agent("ask", cleaned, "error", str(err))
        return {
            "ok": False,
            "configured": True,
            "answer": f"Maaf, asisten AI gagal memproses permintaan: {err}",
            "tool_calls_used": tool_calls_used,
        }


def get_cached_daily_summary(tanggal: str) -> dict[str, Any] | None:
    """Mengambil ringkasan harian dari cache jika sudah pernah dibuat untuk tanggal tersebut."""
    tgl = _validate_date(tanggal, "tanggal")
    conn = get_agent_log_connection()
    try:
        row = conn.execute(
            "SELECT tanggal, summary_text, model, created_at FROM ringkasan_cache WHERE tanggal = ?",
            (tgl,),
        ).fetchone()
        if row is None:
            return None
        return {
            "ok": True,
            "configured": True,
            "cached": True,
            "tanggal": row["tanggal"],
            "summary": row["summary_text"],
            "model": row["model"],
            "created_at": row["created_at"],
        }
    finally:
        conn.close()


def generate_daily_summary(
    tanggal: str | None = None,
    force_refresh: bool = False,
    cfg: AgentConfig | None = None,
) -> dict[str, Any]:
    """Membuat ringkasan penjualan harian dengan cache per tanggal di agent_log.db."""
    tgl = _validate_date(tanggal or datetime.now().strftime("%Y-%m-%d"), "tanggal")

    if not force_refresh:
        cached = get_cached_daily_summary(tgl)
        if cached is not None:
            _log_agent("daily_summary", tgl, "cache_hit", cached["summary"])
            return cached

    active_cfg = cfg or load_agent_config()
    if not active_cfg.is_configured:
        _log_agent("daily_summary", tgl, "not_configured", "API key belum dikonfigurasi")
        return {
            "ok": False,
            "configured": False,
            "cached": False,
            "tanggal": tgl,
            "summary": "Ringkasan AI belum dikonfigurasi. Tambahkan LLM_API_KEY pada file .env.",
        }

    try:
        daily_data = get_ringkasan_harian(tgl)
        low_stock_data = get_stok_rendah(5)
        prompt = (
            f"Buat ringkasan laporan harian toko untuk tanggal {tgl} dalam Bahasa Indonesia yang rapi dan siap cetak (3-5 poin singkat).\n"
            f"Data penjualan: {json.dumps(daily_data, ensure_ascii=False)}\n"
            f"Data stok rendah: {json.dumps(low_stock_data, ensure_ascii=False)}\n"
            "Gunakan hanya angka dari data di atas."
        )
        resp = _post_chat_completions(
            active_cfg,
            {
                "model": active_cfg.model,
                "messages": [
                    {"role": "system", "content": "Kamu adalah asisten pelaporan SmartPOS. Tulis ringkasan singkat berbasis data nyata."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.2,
            },
        )
        summary_text = (resp["choices"][0]["message"].get("content") or "").strip()
        if not summary_text:
            raise RuntimeError("Respons ringkasan kosong dari LLM.")

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn = get_agent_log_connection()
        try:
            # Simpan atau perbarui cache ringkasan untuk tanggal tersebut
            conn.execute(
                "INSERT OR REPLACE INTO ringkasan_cache (tanggal, summary_text, model, created_at) "
                "VALUES (?, ?, ?, ?)",
                (tgl, summary_text, active_cfg.model, now_str),
            )
            conn.commit()
        finally:
            conn.close()

        _log_agent("daily_summary", tgl, "generated", summary_text)
        return {
            "ok": True,
            "configured": True,
            "cached": False,
            "tanggal": tgl,
            "summary": summary_text,
            "model": active_cfg.model,
            "created_at": now_str,
        }
    except Exception as err:
        _log_agent("daily_summary", tgl, "error", str(err))
        return {
            "ok": False,
            "configured": True,
            "cached": False,
            "tanggal": tgl,
            "summary": f"Gagal membuat ringkasan harian: {err}",
        }


def invalidate_daily_summary_cache(tanggal: str) -> None:
    """Menghapus cache ringkasan harian untuk tanggal tertentu (mis. saat transaksi dibatalkan)."""
    try:
        tgl = _validate_date(tanggal, "tanggal")
    except ValueError:
        return
    conn = get_agent_log_connection()
    try:
        conn.execute("DELETE FROM ringkasan_cache WHERE tanggal = ?", (tgl,))
        conn.commit()
    finally:
        conn.close()
