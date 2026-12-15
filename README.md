# SSCASN BKN Scraper (`daftar-formasi`)

Script Playwright untuk mengambil seluruh data formasi dari `https://sscasn.bkn.go.id/daftar-formasi/` dengan mengintersepsi respons API resmi (`api-rekrutmen.bkn.go.id/portal/api/`).

Karena halaman SSCASN memuat seluruh dataset formasi per event/seleksi sekaligus di awal (lalu melakukan filter dan *infinite scroll* di sisi klien), script ini **tidak perlu** melakukan klik paginasi ribuan kali. Cukup membuka halaman dan berpindah antar tab seleksi (`button[data-tabid]`).

## Instalasi

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

> **Alternatif tanpa download Chromium:** Jika sudah memiliki Google Chrome atau Microsoft Edge terinstal, Anda bisa langsung memakai `--channel chrome` atau `--channel msedge` saat menjalankan script.

## Cara Menjalankan

Ambil semua tab seleksi dan simpan JSON mentah ke folder `sscasn_raw/`:

```powershell
python scrape_sscasn.py
```

Sekalian ekspor ke CSV (`--csv`) dan tampilkan browser (`--headed`):

```powershell
python scrape_sscasn.py --csv --headed
```

Hanya ambil tab seleksi yang aktif saat awal dibuka:

```powershell
python scrape_sscasn.py --active-only
```

## Opsi CLI

| Opsi | Keterangan |
|---|---|
| `--out-dir DIR` | Folder output (default: `sscasn_raw`) |
| `--active-only` | Hanya ambil tab aktif pertama |
| `--headed` | Tampilkan jendela browser |
| `--channel {chrome,msedge}` | Pakai Chrome/Edge bawaan sistem |
| `--csv` | Ekspor hasil list JSON ke format CSV (`utf-8-sig`) |
