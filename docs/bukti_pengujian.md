# Bukti Pengujian SmartPOS (Warm Edition)

- **Nama Aplikasi:** SmartPOS
- **Anggota Kelompok:** Muhammad Naufal Ali Akbar (312310687), Muhammad Alghofiqi (312310207), & Astian Handal Cahya Putra (312310527)
- **Waktu Pengujian:** 25–26 November 2026
- **Perintah Pengujian:** `python -m pytest -v`

## 1. Ringkasan Hasil Pengujian Otomatis (14 Skenario)

Seluruh **14 skenario pengujian** pada `tests/test_smartpos.py` berhasil dijalankan pada environment terisolasi dan **14/14 PASSED** dalam **1.96 detik**.

| No | Skenario Pengujian | Fungsi Test | Status |
|---|---|---|---|
| 1 | Database dibuat dari awal beserta kolom `diskon` | `test_01_db_created_from_scratch` | PASSED |
| 2 | Seed dijalankan berulang tanpa duplikasi data | `test_02_seed_idempotent` | PASSED |
| 3 | Produk bisa tambah, tampil, ubah, dan hapus | `test_03_product_crud` | PASSED |
| 4 | Kode produk duplikat ditolak (`IntegrityError`) | `test_04_duplicate_product_code_rejected` | PASSED |
| 5 | Pencarian kata kunci dan filter stok rendah bekerja | `test_05_search_and_filter_work` | PASSED |
| 6 | Transaksi >1 produk berhasil + validasi diskon backend | `test_06_multi_product_transaction_and_discount` | PASSED |
| 7 | Stok berkurang sesuai jumlah pembelian | `test_07_stock_decreases_after_purchase` | PASSED |
| 8 | Stok kurang menyebabkan transaksi ditolak | `test_08_insufficient_stock_rejected` | PASSED |
| 9 | Pembayaran kurang dari total transaksi ditolak | `test_09_insufficient_payment_rejected` | PASSED |
| 10 | `rollback()` membatalkan semua perubahan saat proses gagal | `test_10_rollback_cancels_all_changes_on_failure` | PASSED |
| 11 | Riwayat tetap menyimpan nama & harga lama walau produk diedit | `test_11_history_preserves_snapshot_after_product_edit` | PASSED |
| 12 | Export Excel valid dan memiliki sheet `Rekap per Produk` + `Diskon` | `test_12_export_excel_valid_with_product_recap` | PASSED |
| 13 | Backup database dibuat via `Connection.backup()` & bisa diunduh | `test_13_backup_created_and_downloadable` | PASSED |
| 14 | Semua menu utama dapat diakses tanpa error (HTTP 200) | `test_14_all_main_menus_accessible` | PASSED |

## 2. Log Eksekusi Nyata `pytest`

```text
============================= test session starts =============================
platform win32 -- Python 3.13.7, pytest-9.2.0, pluggy-1.7.0 -- C:\Python313\python.exe
cachedir: .pytest_cache
rootdir: E:\Perkuliahan\Naufal\Semester7\AutomationSystem\Tugas Sesi 11\smartpos copy
plugins: anyio-4.14.1
collecting ... collected 14 items

tests/test_smartpos.py::test_01_db_created_from_scratch PASSED           [  7%]
tests/test_smartpos.py::test_02_seed_idempotent PASSED                   [ 14%]
tests/test_smartpos.py::test_03_product_crud PASSED                      [ 21%]
tests/test_smartpos.py::test_04_duplicate_product_code_rejected PASSED   [ 28%]
tests/test_smartpos.py::test_05_search_and_filter_work PASSED            [ 35%]
tests/test_smartpos.py::test_06_multi_product_transaction_and_discount PASSED [ 42%]
tests/test_smartpos.py::test_07_stock_decreases_after_purchase PASSED    [ 50%]
tests/test_smartpos.py::test_08_insufficient_stock_rejected PASSED       [ 57%]
tests/test_smartpos.py::test_09_insufficient_payment_rejected PASSED     [ 64%]
tests/test_smartpos.py::test_10_rollback_cancels_all_changes_on_failure PASSED [ 71%]
tests/test_smartpos.py::test_11_history_preserves_snapshot_after_product_edit PASSED [ 78%]
tests/test_smartpos.py::test_12_export_excel_valid_with_product_recap PASSED [ 85%]
tests/test_smartpos.py::test_13_backup_created_and_downloadable PASSED   [ 92%]
tests/test_smartpos.py::test_14_all_main_menus_accessible PASSED         [100%]

======================== 14 passed, 1 warning in 1.96s ========================
```

## 3. Verifikasi UI (Playwright) & Output Nyata

Pengujian end-to-end dijalankan pada server lokal `http://127.0.0.1:5000` menggunakan Playwright:
- Melakukan transaksi nyata di halaman Kasir (`/kasir`) dengan diskon `Rp2.000` dan pembayaran `Rp50.000`.
- Mengambil 7 screenshot halaman utama di `docs/screenshots/` (`01_dashboard.png` s.d. `07_backup.png`).
- Menghasilkan file export Excel nyata di `exports/` dan memverifikasi struktur 3 worksheet menggunakan `openpyxl`:
  - `Ringkasan Transaksi` (memuat kolom `Subtotal`, `Diskon`, `Total harga`, `Jumlah bayar`, `Kembalian`)
  - `Detail Penjualan`
  - `Rekap per Produk` (memuat `Nomor`, `Nama produk`, `Jumlah terjual`, `Total pendapatan`)
- Membuat dan memverifikasi file backup `.db` di `backups/` menggunakan `sqlite3.Connection.backup()`.
