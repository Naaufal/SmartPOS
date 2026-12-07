"""Tool read-only untuk asisten AI SmartPOS dengan query SQL tetap dan parameterized (?)."""
from datetime import datetime
from typing import Any
from agent.db import get_readonly_pos_connection


def _validate_date(value: Any, label: str = "tanggal") -> str:
    """Memastikan tanggal berformat YYYY-MM-DD yang valid."""
    if not isinstance(value, str):
        raise ValueError(f"{label} harus berupa string YYYY-MM-DD.")
    cleaned = value.strip()
    try:
        datetime.strptime(cleaned, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"Format {label} tidak valid, gunakan YYYY-MM-DD.")
    return cleaned


def _validate_int_range(value: Any, label: str, minimum: int, maximum: int) -> int:
    """Memastikan bilangan bulat berada dalam rentang yang diizinkan."""
    try:
        num = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} harus berupa angka bulat.")
    if num < minimum or num > maximum:
        raise ValueError(f"{label} harus di antara {minimum} dan {maximum}.")
    return num


def get_ringkasan_harian(tanggal: str) -> dict[str, Any]:
    """Mengambil jumlah transaksi, total omzet, total diskon, dan 3 produk terlaris pada satu tanggal."""
    tgl = _validate_date(tanggal, "tanggal")
    conn = get_readonly_pos_connection()
    try:
        # Menghitung jumlah transaksi, total pendapatan bersih, dan total diskon (mengecualikan transaksi dibatalkan)
        summary = conn.execute(
            "SELECT COUNT(*) AS jumlah_transaksi, "
            "COALESCE(SUM(total_harga), 0) AS total_pendapatan, "
            "COALESCE(SUM(diskon), 0) AS total_diskon "
            "FROM transaksi WHERE date(tanggal_transaksi) = ? AND COALESCE(status, 'selesai') = 'selesai'",
            (tgl,),
        ).fetchone()
        # Mengambil 3 produk terlaris pada tanggal tersebut untuk konteks ringkasan harian
        top_items = conn.execute(
            "SELECT d.nama_produk, SUM(d.jumlah) AS jumlah_terjual, SUM(d.subtotal) AS total_penjualan "
            "FROM detail_transaksi d "
            "INNER JOIN transaksi t ON t.id = d.transaksi_id "
            "WHERE date(t.tanggal_transaksi) = ? AND COALESCE(t.status, 'selesai') = 'selesai' "
            "GROUP BY d.produk_id, d.nama_produk "
            "ORDER BY jumlah_terjual DESC, total_penjualan DESC LIMIT 3",
            (tgl,),
        ).fetchall()
        return {
            "tanggal": tgl,
            "jumlah_transaksi": summary["jumlah_transaksi"],
            "total_pendapatan": summary["total_pendapatan"],
            "total_diskon": summary["total_diskon"],
            "produk_teratas": [dict(row) for row in top_items],
        }
    finally:
        conn.close()


def get_perbandingan_omzet(tanggal_awal: str, tanggal_pembanding: str) -> dict[str, Any]:
    """Membandingkan omzet dan jumlah transaksi antara dua tanggal."""
    tgl_a = _validate_date(tanggal_awal, "tanggal_awal")
    tgl_b = _validate_date(tanggal_pembanding, "tanggal_pembanding")
    conn = get_readonly_pos_connection()
    try:
        query = (
            "SELECT COUNT(*) AS jumlah_transaksi, COALESCE(SUM(total_harga), 0) AS total_pendapatan "
            "FROM transaksi WHERE date(tanggal_transaksi) = ? AND COALESCE(status, 'selesai') = 'selesai'"
        )
        row_a = conn.execute(query, (tgl_a,)).fetchone()
        row_b = conn.execute(query, (tgl_b,)).fetchone()
        omzet_a = row_a["total_pendapatan"]
        omzet_b = row_b["total_pendapatan"]
        return {
            "tanggal_awal": {
                "tanggal": tgl_a,
                "jumlah_transaksi": row_a["jumlah_transaksi"],
                "total_pendapatan": omzet_a,
            },
            "tanggal_pembanding": {
                "tanggal": tgl_b,
                "jumlah_transaksi": row_b["jumlah_transaksi"],
                "total_pendapatan": omzet_b,
            },
            "selisih_omzet": omzet_a - omzet_b,
        }
    finally:
        conn.close()


def get_produk_terlaris(tanggal_mulai: str, tanggal_selesai: str, limit: int = 5) -> dict[str, Any]:
    """Mengambil daftar produk paling laku dalam rentang tanggal tertentu."""
    mulai = _validate_date(tanggal_mulai, "tanggal_mulai")
    selesai = _validate_date(tanggal_selesai, "tanggal_selesai")
    if mulai > selesai:
        raise ValueError("tanggal_mulai tidak boleh lebih besar dari tanggal_selesai.")
    batas = _validate_int_range(limit, "limit", 1, 20)

    conn = get_readonly_pos_connection()
    try:
        # Agregasi jumlah terjual dan total pendapatan per produk dalam rentang tanggal (transaksi selesai)
        rows = conn.execute(
            "SELECT d.nama_produk, SUM(d.jumlah) AS total_terjual, SUM(d.subtotal) AS total_pendapatan "
            "FROM detail_transaksi d "
            "INNER JOIN transaksi t ON t.id = d.transaksi_id "
            "WHERE date(t.tanggal_transaksi) BETWEEN ? AND ? AND COALESCE(t.status, 'selesai') = 'selesai' "
            "GROUP BY d.produk_id, d.nama_produk "
            "ORDER BY total_terjual DESC, total_pendapatan DESC LIMIT ?",
            (mulai, selesai, batas),
        ).fetchall()
        return {
            "tanggal_mulai": mulai,
            "tanggal_selesai": selesai,
            "produk": [dict(r) for r in rows],
        }
    finally:
        conn.close()


def get_stok_rendah(batas_stok: int = 5) -> dict[str, Any]:
    """Mengambil daftar produk yang stoknya kurang dari atau sama dengan batas_stok."""
    batas = _validate_int_range(batas_stok, "batas_stok", 0, 100)
    conn = get_readonly_pos_connection()
    try:
        # Mengambil produk stok rendah beserta nama kategorinya
        rows = conn.execute(
            "SELECT p.kode_produk, p.nama_produk, k.nama_kategori, p.stok, p.harga "
            "FROM produk p INNER JOIN kategori k ON k.id = p.kategori_id "
            "WHERE p.stok <= ? ORDER BY p.stok ASC, p.nama_produk ASC LIMIT 20",
            (batas,),
        ).fetchall()
        return {
            "batas_stok": batas,
            "jumlah": len(rows),
            "produk": [dict(r) for r in rows],
        }
    finally:
        conn.close()


def cari_produk(kata_kunci: str) -> dict[str, Any]:
    """Mencari produk berdasarkan kode atau nama produk."""
    if not isinstance(kata_kunci, str) or not kata_kunci.strip():
        raise ValueError("kata_kunci wajib diisi.")
    keyword = kata_kunci.strip()
    if len(keyword) > 50:
        raise ValueError("kata_kunci maksimal 50 karakter.")
    pattern = f"%{keyword}%"

    conn = get_readonly_pos_connection()
    try:
        rows = conn.execute(
            "SELECT p.kode_produk, p.nama_produk, k.nama_kategori, p.harga, p.stok "
            "FROM produk p INNER JOIN kategori k ON k.id = p.kategori_id "
            "WHERE p.kode_produk LIKE ? OR p.nama_produk LIKE ? "
            "ORDER BY p.nama_produk ASC LIMIT 10",
            (pattern, pattern),
        ).fetchall()
        return {
            "kata_kunci": keyword,
            "jumlah": len(rows),
            "hasil": [dict(r) for r in rows],
        }
    finally:
        conn.close()


TOOL_REGISTRY = {
    "get_ringkasan_harian": get_ringkasan_harian,
    "get_perbandingan_omzet": get_perbandingan_omzet,
    "get_produk_terlaris": get_produk_terlaris,
    "get_stok_rendah": get_stok_rendah,
    "cari_produk": cari_produk,
}

TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "get_ringkasan_harian",
            "description": "Ambil jumlah transaksi, total omzet, total diskon, dan 3 produk teratas pada satu tanggal.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tanggal": {"type": "string", "description": "Tanggal format YYYY-MM-DD"},
                },
                "required": ["tanggal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_perbandingan_omzet",
            "description": "Bandingkan omzet dan jumlah transaksi antara dua tanggal (misal hari ini vs kemarin).",
            "parameters": {
                "type": "object",
                "properties": {
                    "tanggal_awal": {"type": "string", "description": "Tanggal utama format YYYY-MM-DD"},
                    "tanggal_pembanding": {"type": "string", "description": "Tanggal pembanding format YYYY-MM-DD"},
                },
                "required": ["tanggal_awal", "tanggal_pembanding"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_produk_terlaris",
            "description": "Ambil daftar produk terlaris dalam rentang tanggal tertentu.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tanggal_mulai": {"type": "string", "description": "Tanggal awal format YYYY-MM-DD"},
                    "tanggal_selesai": {"type": "string", "description": "Tanggal akhir format YYYY-MM-DD"},
                    "limit": {"type": "integer", "description": "Jumlah produk (1-20), default 5"},
                },
                "required": ["tanggal_mulai", "tanggal_selesai"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stok_rendah",
            "description": "Ambil daftar produk dengan stok menipis (<= batas_stok).",
            "parameters": {
                "type": "object",
                "properties": {
                    "batas_stok": {"type": "integer", "description": "Batas stok (0-100), default 5"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cari_produk",
            "description": "Cari informasi harga dan stok produk berdasarkan nama atau kode.",
            "parameters": {
                "type": "object",
                "properties": {
                    "kata_kunci": {"type": "string", "description": "Nama atau kode produk"},
                },
                "required": ["kata_kunci"],
            },
        },
    },
]


def execute_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Menjalankan tool yang diizinkan secara aman dan mengembalikan dict hasil atau error."""
    fn = TOOL_REGISTRY.get(name)
    if fn is None:
        return {"error": f"Tool '{name}' tidak terdaftar."}
    args = arguments if isinstance(arguments, dict) else {}
    try:
        return fn(**args)
    except (ValueError, TypeError) as err:
        return {"error": str(err)}
