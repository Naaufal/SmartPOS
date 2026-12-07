# SmartPOS — Flask & SQLite

Aplikasi Point of Sale (POS) berbasis web untuk manajemen kasir, inventaris produk, riwayat transaksi, ekspor laporan Excel, pencadangan database, asisten AI read-only, serta notifikasi rekap stok menipis berkala ke Telegram menggunakan **Python**, **Flask**, dan **SQLite (`sqlite3`)** dengan tema visual **Warm Paper Tactile (Editorial Ledger)**.

## Identitas Pengembang & Anggota Kelompok
- **Nama Aplikasi:** SmartPOS
- **Mata Kuliah:** Automation System — Pengembangan SmartPOS
- **Anggota Kelompok:**
  1. **Muhammad Naufal Ali Akbar** — NIM `312310687`
  2. **Muhammad Alghofiqi** — NIM `312310207`
  3. **Astian Handal Cahya Putra** — NIM `312310527`

---

## Struktur Proyek

```text
smartpos/
├── app.py                  # Aplikasi utama Flask, route POS, asisten AI, & startup worker
├── database.py             # Helper koneksi SQLite utama (smartpos.db)
├── init_db.py              # Inisialisasi & migrasi idempotent database utama
├── schema.sql              # Skema tabel kategori, produk, transaksi, detail_transaksi
├── requirements.txt        # Dependensi Python (Flask, openpyxl)
├── .env.example            # Contoh konfigurasi environment untuk AI & Telegram
├── agent/
│   ├── config.py           # Pembaca konfigurasi .env (LLM utama, fallback Groq, Telegram, alert)
│   ├── db.py               # Koneksi read-only (?mode=ro) ke smartpos.db & init agent_log.db
│   ├── tools.py            # 5 tool read-only tervalidasi (tanpa text-to-SQL)
│   ├── service.py          # Klien Chat Completions (retry + fallback Groq) & cache ringkasan harian
│   └── alerts.py           # Worker thread daemon rekap stok menipis berkala ke Telegram
├── templates/              # Template HTML Jinja2 (Bootstrap 5 + Warm Paper UI)
├── static/
│   ├── css/style.css       # Desain Warm Paper Tactile / Editorial Ledger
│   └── js/script.js        # Interaksi kasir, filter, konfirmasi, & formatter .ai-markdown
├── tests/
│   ├── test_smartpos.py    # 14 skenario pengujian fitur POS
│   ├── test_agent.py       # 13 skenario pengujian Asisten AI & keamanan read-only
│   └── test_alerts.py      # 5 skenario pengujian worker rekap berkala Telegram
└── docs/                   # Dokumentasi penjelasan kode, bukti pengujian, & screenshot
```

---

## Fitur Utama & Pengembangan Tambahan

### Fitur Bawaan yang Dipertahankan
- Manajemen Kategori (Tambah, Ubah, Hapus dengan proteksi relasi).
- Manajemen Produk (CRUD, pencarian kata kunci, filter kategori, filter stok rendah $\le 5$, pengurutan, validasi kode produk unik).
- Kasir interaktif dengan keranjang belanja dan validasi stok/pembayaran.
- Riwayat Transaksi, filter kode/tanggal, dan cetak struk.
- Export laporan penjualan ke Microsoft Excel (`.xlsx`).
- Backup database aman menggunakan `sqlite3.Connection.backup()`.

### Pengembangan Tambahan
1. **Lima Produk Terlaris di Dashboard:** Menampilkan peringkat 5 produk dengan penjualan tertinggi menggunakan agregasi SQL (`SUM()`, `GROUP BY`, `ORDER BY`, `LIMIT 5`) dari `detail_transaksi`.
2. **Diskon Transaksi (Validasi Server-Side):** Penambahan kolom `diskon` pada tabel `transaksi`, input diskon pada halaman Kasir, serta validasi ketat di backend (`diskon >= 0`, `diskon <= subtotal`, perhitungan ulang `total_harga` dan `kembalian` di server) dalam transaksi atomik `BEGIN IMMEDIATE`. Nilai diskon ditampilkan di struk, riwayat transaksi, dan file Excel.
3. **Worksheet "Rekap per Produk" pada Export Excel:** Menambahkan sheet ke-3 bernama `Rekap per Produk` yang merangkum jumlah terjual dan total pendapatan per produk sesuai filter tanggal yang sedang aktif.
4. **Desain Visual Warm Paper Tactile (Editorial Ledger):** Palet warna kertas hangat (`#FAF5E8`), tinta gelap (`#1C1917`), dan aksen *Terracotta* (`#9A3412`), tipografi `Outfit`, `Plus Jakarta Sans`, dan `JetBrains Mono` (`tabular-nums`), navigasi *sticky top nav*, responsif pada layar laptop/mobile, konfirmasi penghapusan, serta *empty state* di seluruh daftar.
5. **Asisten AI Admin & Ringkasan Harian Ter-Cache (`agent/`):**
   - Halaman **Asisten AI** (`/asisten`) untuk tanya-jawab data penjualan dan stok menggunakan 5 *tool read-only* tervalidasi (`get_ringkasan_harian`, `get_perbandingan_omzet`, `get_produk_terlaris`, `get_stok_rendah`, `cari_produk`) dengan koneksi `?mode=ro` pada `smartpos.db` (tanpa *text-to-SQL*).
   - Tampilan jawaban asisten dilengkapi *formatter* Markdown ringan (`.ai-markdown` di `static/js/script.js`) agar tabel, daftar, dan penekanan teks tampil rapi.
   - **Ringkasan Harian AI** (`/transaksi/ringkasan`) pada halaman `/transaksi` yang dapat dicetak dan di-cache per tanggal di `database/agent_log.db` untuk menghemat kuota API.
   - Mendukung retry otomatis pada HTTP `429`/`503` serta *fallback* otomatis ke Groq (`LLM_FALLBACK_*`). Aplikasi tetap berjalan normal meski tanpa API key (halaman asisten menampilkan status belum dikonfigurasi).
6. **Rekap Berkala Stok Menipis ke Telegram (`agent/alerts.py`):**
   - *Thread daemon* di `app.py` (dengan *guard* reloader debug Flask `WERKZEUG_RUN_MAIN`) bangun setiap 60 detik dan mengirim rekap produk menipis/habis (`stok <= 5`) ke Telegram Bot API hanya pada jam operasional (`ALERT_START_HOUR..ALERT_END_HOUR`).
   - Mengirim sekali saat aplikasi start jika rekap terakhir lebih tua dari 30 menit (atau belum pernah dikirim), lalu berkala setiap `ALERT_INTERVAL_HOURS` (default 2 jam) jika ada stok menipis/habis.
   - Status pengiriman terakhir disimpan pada tabel `rekap_state` di `database/agent_log.db`. Error Telegram dicatat ke `agent_logs` tanpa menghentikan *thread*.
7. **Pembatalan Transaksi / Void (`/transaksi/<id>/batal`):**
   - Admin dapat membatalkan transaksi berstatus `selesai` dari halaman Detail Struk (dengan alasan opsional dan konfirmasi) tanpa menghapus riwayat audit.
   - Pembatalan berjalan dalam transaksi atomik (`BEGIN IMMEDIATE ... COMMIT`), mengembalikan stok seluruh produk terkait, mencatat `alasan_batal` & `dibatalkan_pada`, menghapus cache ringkasan AI tanggal tersebut, serta mengecualikan transaksi `dibatalkan` dari omzet Dashboard, 5 Produk Terlaris, Rekap Excel, dan tool Asisten AI.

---

## Daftar Route Aplikasi

| Route | Metode | Fungsi |
|---|---|---|
| `/` | `GET` | Dashboard ringkasan penjualan, stok rendah, & 5 produk terlaris |
| `/kasir` | `GET` | Halaman kasir interaktif |
| `/kasir/checkout` | `POST` | Validasi keranjang & diskon server-side, simpan transaksi atomik |
| `/produk` | `GET`, `POST` | Daftar, pencarian, filter, & CRUD produk |
| `/kategori` | `GET`, `POST` | Daftar & CRUD kategori produk |
| `/transaksi` | `GET` | Riwayat transaksi, filter tanggal/kode, & tombol ringkasan harian |
| `/transaksi/<id>` | `GET` | Detail & cetak struk transaksi |
| `/transaksi/<id>/batal` | `POST` | Batalkan transaksi (*void*), kembalikan stok, & simpan alasan opsional |
| `/transaksi/export` | `GET` | Unduh laporan penjualan Excel (`.xlsx`) |
| `/transaksi/ringkasan` | `POST` | Buat/muat ringkasan harian AI ter-cache siap cetak |
| `/backup` | `GET`, `POST` | Pencadangan database `smartpos.db` |
| `/asisten` | `GET`, `POST` | Halaman tanya-jawab Asisten AI read-only |

---

## Struktur & Perubahan Database

### 1. Database Utama (`database/smartpos.db` — `schema.sql` & `init_db.py`)
Penambahan kolom `diskon` pada tabel `transaksi` di `schema.sql`:
```sql
CREATE TABLE IF NOT EXISTS transaksi (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kode_transaksi TEXT NOT NULL UNIQUE,
    tanggal_transaksi TEXT NOT NULL,
    diskon INTEGER NOT NULL DEFAULT 0 CHECK (diskon >= 0),
    total_harga INTEGER NOT NULL CHECK (total_harga >= 0),
    jumlah_bayar INTEGER NOT NULL CHECK (jumlah_bayar >= total_harga),
    kembalian INTEGER NOT NULL CHECK (kembalian >= 0),
    status TEXT NOT NULL DEFAULT 'selesai' CHECK (status IN ('selesai', 'dibatalkan')),
    alasan_batal TEXT,
    dibatalkan_pada TEXT
);
```
Script `init_db.py` bersifat **idempotent**: aman dijalankan berulang kali tanpa menduplikasi data kategori/produk (`INSERT OR IGNORE`) dan otomatis menambahkan kolom `diskon` melalui `PRAGMA table_info(transaksi)` jika database lama belum memilikinya.

### 2. Database Asisten & Alert (`database/agent_log.db` — `agent/db.py`)
Terpisah dari database utama agar pencatatan aktivitas AI dan status rekap tidak mencemari data transaksi POS:
- `agent_logs`: Mencatat waktu, aksi (`chat`, `ringkasan`, `alert`), prompt/tanggal, status (`ok`/`error`), dan cuplikan respons.
- `ringkasan_cache`: Menyimpan hasil ringkasan harian AI per `tanggal` (`PRIMARY KEY`) agar permintaan ulang di hari yang sama tidak memanggil API lagi.
- `rekap_state`: Menyimpan waktu pengiriman rekap Telegram terakhir (`last_sent_at`), status (`last_status`), dan ringkasan pesan (`last_message`).

---

## Query SQL Penting

1. **Lima Produk Terlaris (`app.py` — `dashboard()`):**
   ```sql
   SELECT d.produk_id, d.nama_produk,
          SUM(d.jumlah) AS total_terjual,
          SUM(d.subtotal) AS total_pendapatan
   FROM detail_transaksi d
   GROUP BY d.produk_id, d.nama_produk
   ORDER BY total_terjual DESC, total_pendapatan DESC
   LIMIT 5
   ```
   *Penjelasan:* Mengakumulasi total kuantitas dan pendapatan per produk dari `detail_transaksi`, lalu mengurutkan dari yang paling laris sebanyak 5 baris.

2. **Rekapitulasi Penjualan per Produk (`app.py` — `export_excel()`):**
   ```sql
   SELECT d.nama_produk, SUM(d.jumlah) AS jumlah_terjual, SUM(d.subtotal) AS total_pendapatan
   FROM detail_transaksi d
   INNER JOIN transaksi t ON t.id = d.transaksi_id
   WHERE ...
   GROUP BY d.produk_id, d.nama_produk
   ORDER BY jumlah_terjual DESC, total_pendapatan DESC
   ```
   *Penjelasan:* Menggabungkan `detail_transaksi` dengan `transaksi` menggunakan `INNER JOIN` agar rekap penjualan per produk mengikuti filter tanggal/kode transaksi yang dipilih.

3. **Deteksi Stok Menipis (`agent/tools.py` & `agent/alerts.py`):**
   ```sql
   SELECT p.kode_produk, p.nama_produk, COALESCE(k.nama_kategori, '-') AS nama_kategori,
          p.stok, p.harga
   FROM produk p
   LEFT JOIN kategori k ON k.id = p.kategori_id
   WHERE p.stok <= ?
   ORDER BY p.stok ASC, p.nama_produk ASC
   ```
   *Penjelasan:* Mengambil daftar produk dengan stok di bawah atau sama dengan batas ambang (`5`) menggunakan *parameterized query* `?` pada koneksi read-only.

---

## Cara Instalasi, Konfigurasi, dan Menjalankan

### 1. Instalasi & Menjalankan (Windows PowerShell / CMD)
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python init_db.py
python app.py
```

### 2. Instalasi & Menjalankan (macOS / Linux Terminal)
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 init_db.py
python3 app.py
```

### 3. Konfigurasi `.env` (Opsional untuk Asisten AI & Alert Telegram)
Salin `.env.example` menjadi `.env` di root proyek lalu isi nilai yang diperlukan (jangan pernah commit `.env`):
- **LLM Utama:** `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_TIMEOUT`
- **LLM Fallback (Groq, opsional):** `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL`, `LLM_FALLBACK_MODEL`
- **Alert Telegram (opsional):** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (isi dengan Chat ID akun/grup pribadi, bukan ID bot), `ALERT_INTERVAL_HOURS` (default `2`), `ALERT_START_HOUR` (default `8`), `ALERT_END_HOUR` (default `21`).

> Aplikasi tetap berjalan penuh tanpa `.env`; fitur POS tidak terpengaruh dan halaman `/asisten` akan menampilkan pesan bahwa API key belum dikonfigurasi.

Buka browser dan akses **`http://127.0.0.1:5000`**.

---

## Cara Menguji

Seluruh skenario pengujian otomatis tersedia di `tests/test_smartpos.py` (15 skenario POS), `tests/test_agent.py` (15 skenario Asisten AI), dan `tests/test_alerts.py` (5 skenario Rekap Berkala Telegram) dengan total **35 pengujian**:
```bash
python -m pytest -v
```
Hasil lengkap pengujian juga terdokumentasi di [docs/bukti_pengujian.md](docs/bukti_pengujian.md) dan penjelasan arsitektur di [docs/PENJELASAN_KODE.md](docs/PENJELASAN_KODE.md).

---

## Tangkapan Layar (Screenshots)

| Halaman | Preview |
|---|---|
| **Dashboard** (Statistik & 5 Produk Terlaris) | ![Dashboard](docs/screenshots/01_dashboard.png) |
| **Kasir** (Keranjang & Input Diskon) | ![Kasir](docs/screenshots/02_kasir.png) |
| **Produk** | ![Produk](docs/screenshots/03_produk.png) |
| **Kategori** | ![Kategori](docs/screenshots/04_kategori.png) |
| **Riwayat Transaksi** | ![Riwayat](docs/screenshots/05_transaksi.png) |
| **Detail Struk Transaksi** | ![Struk](docs/screenshots/06_transaksi_detail.png) |
| **Backup Database** | ![Backup](docs/screenshots/07_backup.png) |

---

## Kendala dan Solusi
- **Kendala 1: Database lama belum memiliki kolom `diskon`.**  
  *Solusi:* Menambahkan pengecekan `PRAGMA table_info(transaksi)` di `init_db.py` agar kolom `diskon` ditambahkan secara otomatis dengan `ALTER TABLE` tanpa menghapus data transaksi yang sudah ada.
- **Kendala 2: Perhitungan diskon di browser bisa dimanipulasi.**  
  *Solusi:* Perhitungan di `static/js/script.js` hanya bersifat pratinjau UI; seluruh validasi (`0 <= diskon <= subtotal`) serta perhitungan `total_harga` dan `kembalian` dijalankan ulang secara mutlak di `app.py` menggunakan harga resmi dari database.
- **Kendala 3: Layanan LLM utama sementara sibuk (`503`) atau permintaan diblokir Cloudflare (`403 error code: 1010`).**  
  *Solusi:* Menambahkan header `User-Agent: SmartPOS/1.0`, mekanisme *retry* otomatis untuk `429`/`503`, serta *fallback* otomatis ke endpoint Groq (`LLM_FALLBACK_*`) di `agent/service.py`.
- **Kendala 4: Jawaban asisten AI berisi tabel/format Markdown mentah & Telegram `403` saat `TELEGRAM_CHAT_ID` diisi ID bot.**  
  *Solusi:* Menambahkan *formatter* `.ai-markdown` di `static/js/script.js` untuk merender tabel dan format Markdown dengan rapi, serta memperjelas detail error Telegram API di `agent/alerts.py` agar mudah didiagnosis tanpa menghentikan worker.

---

## Pembagian Tugas Anggota Kelompok
- **Muhammad Naufal Ali Akbar (312310687):** Pengembangan backend Flask, logika transaksi atomik & validasi diskon server-side, integrasi Asisten AI & Rekap Berkala Telegram (`agent/`), serta pengujian otomatis (`pytest`).
- **Muhammad Alghofiqi (312310207):** Perancangan antarmuka UI/UX (*Warm Paper Tactile / Editorial Ledger*) dan pengembangan fitur Export Excel (`Rekap per Produk`).
- **Astian Handal Cahya Putra (312310527):** Perancangan skema & migrasi database SQLite (`schema.sql`, `init_db.py`), fitur Backup Database, serta penyusunan dokumentasi dan laporan.
