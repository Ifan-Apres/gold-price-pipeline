# Gold Price Competitor Pipeline

[![CI Unit Tests](https://github.com/Ifan-Apres/gold-price-pipeline/actions/workflows/ci_unit_tests.yml/badge.svg)](https://github.com/Ifan-Apres/gold-price-pipeline/actions/workflows/ci_unit_tests.yml)
[![Daily Gold Price Pipeline](https://github.com/Ifan-Apres/gold-price-pipeline/actions/workflows/daily_gold_pipeline.yml/badge.svg)](https://github.com/Ifan-Apres/gold-price-pipeline/actions/workflows/daily_gold_pipeline.yml)

Production-grade **Daily Gold Price Competitor Pipeline** untuk mengumpulkan, menormalisasi, memvalidasi, meringkas, dan memvisualisasikan harga emas harian maupun historis dari kompetitor utama di Indonesia secara **tahan banting (*resilient*)**, **anti *silent-failure***, dan **otomatis**.

---

## Arsitektur Sistem

```text
  [11 Source Adapters / Stubs] ──▶ [BaseScraper (Timeout, Tenacity Retry, Session/CSRF)]
                                           │
                                           ▼
                                  [ValidationEngine]  (Zero Silent Failure: >0, Buy >= Buyback)
                                           │
                                           ▼
                                   [AnomalyGuard]     (Cross-Competitor Median + Anti-Cascading DoD)
                                     │          │
                              (Valid)│          │(Quarantined / Failed Snapshot)
                                     ▼          ▼
                            [StorageManager]   [data/quarantine/YYYY-MM-DD/*.json]
                     (SQLite ◀─▶ Parquet/CSV)
                                     │
                 ┌───────────────────┴───────────────────┐
                 ▼                                       ▼
        [SummaryGenerator]                      [DashboardGenerator]
   (reports/latest_summary.md & .json)          (reports/index.html)
```

### Pilar Desain Utama
1. **Isolasi Ketat per Sumber (`src/sources/<source_id>/`):** Setiap sumber memiliki modul `scraper.py` dan `parser.py` terisolasi. Kegagalan HTTP/DOM pada 1 situs tidak akan menghentikan sumber sehat lainnya (*fail-soft*).
2. **Strategi Scraping Hierarkis + Built-in Session/CSRF Helper (`src/core/base_scraper.py`):**
   - Memprioritaskan **Direct JSON API / SSR Payload** (`__NUXT_DATA__`, JSON endpoint) sebelum **Semantic HTML Parser** (berbasis label header kolom & regex gramasi — **nol positional CSS selector** seperti `nth-child`).
   - Built-in cookie jar + `fetch_csrf_from_meta`, `fetch_csrf_from_regex`, dan `post_with_csrf` untuk endpoint Laravel/AJAX (`indogold`, `lakuemas`, `anekalogam`).
   - `tenacity` exponential backoff khusus error transien (`429`/`5xx`/timeout) dan *fail-fast* pada `403`.
3. **Zero Silent Failure (`ValidationEngine` di `src/core/validation.py`):**
   - Parser tidak pernah diizinkan mengembalikan `OK` bila row kosong, harga `0`/`NaN`/negatif, atau terjadi inversi (`customer_buy_price_idr < customer_buyback_price_idr`).
   - Sisi yang sah tidak tersedia (misal `SENTRA BUYBACK` atau `BABY SERIES`) dinormalisasi eksplisit `0 -> None` sebelum validasi.
4. **Anti-Cascading `AnomalyGuard`:**
   - Memisahkan median beli & buyback lintas kompetitor untuk standar 24K, serta memberi batas toleransi khusus bagi `coin_dinar`, seri kolektor/edisi khusus (`BATIK`, `DISNEY`, `BABY`, `GIFT`), dan pecahan mikro (`< 0.5g`).
   - Aturan **`MARKET_SHOCK_ACCEPTED`**: pergerakan DoD `> 10%` yang terkonfirmasi searah oleh median *peer* pada tanggal yang sama (`deviasi <= 10%`) diloloskan agar tidak memicu *anchor deadlock* beruntun (terverifikasi pada shock pasar `2026-01-31` s.d. `2026-02-03`).
5. **Idempotent Storage & Cache Protection (`src/core/storage.py`):**
   - Primary Key UPSERT `(price_date, source_id, brand, series, weight_gram, granularity)` menjamin tidak ada duplikasi saat dijalankan ulang di hari yang sama.
   - Run berstatus `FAILED` tidak pernah menimpa cache valid terakhir dan menyimpan snapshot ke `data/quarantine/`.
   - `data/gold_prices.db` di-ignore dari Git dan direkonstruksi otomatis saat startup dari `data/gold_prices.parquet` (`bootstrap_from_parquet_if_empty()`).
6. **Fail-Soft GitHub Actions & Alerting Kondisional:**
   - Berjalan terjadwal 2x sehari (`09:30 WIB` & `15:00 WIB`), mem-publish ringkasan ke `$GITHUB_STEP_SUMMARY`, memperbarui Parquet/CSV/HTML Dashboard, dan hanya membuka alert Issue/webhook bila ada sumber aktif berstatus `FAILED` atau `ANOMALY_QUARANTINED`.

---

## Cakupan 11 Sumber & Ketersediaan Historis

| `source_id` | Status | Strategi | Cakupan Harian | Ketersediaan Backfill Historis |
| :--- | :--- | :--- | :--- | :--- |
| `treasury` | **Aktif (`OK`)** | `json_api` (`webv2-api`) | Emas digital `1g` (beli & buyback) | **5 tahun harian penuh** (`2021-12-16` – sekarang; baris inversi upstream `2026-05-25` dikarantina otomatis) |
| `pegadaian` | **Aktif (`OK`)** | `json_api` | Tabungan Emas `0.01g` + batangan 10 vendor | **360 hari harian** Tabungan Emas `0.01g` (`jual` & `beli`) |
| `galeri24` | **Aktif (`OK`)** | `json_api` (`__NUXT_DATA__`) | **19/19 kategori** (`111` baris; sell-only & buyback-only dinormalisasi `0 -> None`) | Harian saja (tidak ada endpoint historis) |
| `hrtagold` | **Aktif (`OK`)** | `json_api` | Seri `Gold` (17 denominasi) & `Prime` (3 denominasi) | Harian saja |
| `indogold` | **Aktif (`OK`)** | `json_api` (CSRF + POST) | Multi-brand (`IDG_33`, `LM_1` Antam, `UBS_5`) & tahun cetak | Harian saja |
| `lakuemas` | **Aktif (`OK`)** | `html_semantic` + `json_api` | Emas digital `1g` dari body card (menghindari `<meta>` yang terbalik) | `1M` intraday di-deduplikasi ke `daily`; `6M/1Y` ditandai `granularity=monthly` |
| `sampoernagold` | **Aktif (`OK`)** | `html_semantic` + `json_api` | Tabel multi-gram (`0.5g`–`100g`) | **Harian sejak `2024-01-16`**, khusus harga beli `1g` (`buyback=None`, `spread=None`) |
| `anekalogam` | **Aktif (`OK`)** | `html_semantic` + `json_api` | Spot `100g/g` + 12 Certicard (`0.5g`–`1000g`) | `2024-01-03` s.d. `2026-06-19` (`LM_BARU`, **tanpa interpolasi gap** pasca Juni 2026) |
| `logammulia` | `DISABLED_WAF_BLOCKED` | Stub non-jaringan | Akamai Edge WAF (`403`); harga Antam diwakili distributor resmi (`galeri24`, `pegadaian`, `indogold`, `anekalogam`) | Tidak tersedia |
| `pluang` | `DISABLED_WAF_BLOCKED` | Stub non-jaringan | Akamai Edge WAF (`403`, tanpa bypass) | Tidak tersedia |
| `sakumas` | `DEFERRED_ORIGIN_DOWN` | Stub non-jaringan | Origin timeout (`HTTP 522`) | Tidak tersedia |

---

## Skema Dataset (`data/gold_prices.parquet` & `data/gold_prices.csv`)

**Primary Key UPSERT:** `(price_date, source_id, brand, series, weight_gram, granularity)`

| Kolom | Tipe Parquet | Keterangan |
| :--- | :--- | :--- |
| `price_date` | `string` | Tanggal bisnis `YYYY-MM-DD` (Asia/Jakarta / WIB) |
| `scraped_at_utc` | `string` | Timestamp eksekusi ISO-8601 UTC |
| `source_id` | `string` | Slug sumber eksplisit (`pegadaian`, `galeri24`, `treasury`, dll.) |
| `product_type` | `string` | `digital_gold` \| `physical_bar` \| `coin_dinar` |
| `brand` | `string` | Brand normalisasi (`ANTAM`, `UBS`, `GALERI_24`, `HRTA`, `LOTUS_ARCHI`, `PLATFORM_SPOT`, dll.) |
| `series` | `string` | Varian/seri produk (`REGULER`, `RETRO`, `BATIK`, `BABY_GALERI_24`, `DINAR_G24`, dll.) |
| `weight_gram` | `float64` | Berat kanonik dalam gram (`round(val, 4)`) |
| `customer_buy_price_idr` | `int64` *(nullable)* | Harga konsumen membeli emas dari platform (IDR) |
| `customer_buyback_price_idr` | `int64` *(nullable)* | Harga konsumen menjual emas ke platform (IDR) |
| `price_per_gram_buy_idr` | `float64` *(nullable)* | Harga beli ternormalisasi per 1 gram (`customer_buy_price_idr / weight_gram`) |
| `price_per_gram_buyback_idr` | `float64` *(nullable)* | Harga buyback ternormalisasi per 1 gram (`customer_buyback_price_idr / weight_gram`) |
| `spread_idr` | `int64` *(nullable)* | Selisih mentah pada pecahan terkait |
| `spread_pct` | `float64` *(nullable)* | Persentase spread terhadap harga beli |
| `granularity` | `string` | `daily` \| `intraday` \| `monthly` |
| `source_currency` | `string` | `IDR` |
| `raw_label` | `string` | Audit trail label & tanggal asli dari sumber |
| `fetch_strategy` | `string` | `json_api` \| `html_semantic` \| `browser_xhr` |

---

## Quickstart Lokal

```bash
# 1. Install dependensi (Python 3.11+)
pip install -r requirements.txt

# 2. (Opsional) Salin konfigurasi environment
cp .env.example .env

# 3. Jalankan seluruh unit test (100% offline dengan fixture nyata)
python -m pytest -v

# 4. Uji eksekusi harian tanpa menulis output (dry-run)
python run_daily.py --dry-run

# 5. Jalankan pipeline harian penuh (update SQLite/Parquet/CSV + reports/latest_summary.* + reports/index.html)
python run_daily.py

# 6. Jalankan backfill historis per sumber
python run_backfill.py --source treasury --start 2021-12-16
python run_backfill.py --source pegadaian --start 2025-12-16
python run_backfill.py --source sampoernagold --start 2024-01-01
python run_backfill.py --source anekalogam --start 2024-01-01
python run_backfill.py --source lakuemas --start 2026-01-01
```

Setelah `python run_daily.py` selesai:
- **Ringkasan Markdown & JSON:** buka `reports/latest_summary.md` atau `reports/latest_summary.json`
- **Dashboard HTML Interaktif:** buka `reports/index.html` langsung di browser (mandiri tanpa server backend)

---

## Otomasi GitHub Actions & Alerting

- **`.github/workflows/ci_unit_tests.yml`:** Berjalan pada `push` dan `pull_request` ke `main` dengan `paths-ignore: ['data/**', 'reports/**']` agar auto-commit data harian tidak memicu loop CI.
- **`.github/workflows/daily_gold_pipeline.yml`:**
  - Jadwal otomatis 2x sehari (`09:30 WIB` & `15:00 WIB`) + `workflow_dispatch`.
  - Membutuhkan **Settings → Actions → General → Workflow permissions: Read and write permissions**.
  - Secret opsional di **Settings → Secrets and variables → Actions**: `ALERT_WEBHOOK_URL` / `ALERT_SLACK_WEBHOOK_URL`, `ALERT_TELEGRAM_BOT_TOKEN`, `ALERT_TELEGRAM_CHAT_ID`. Jika tidak diisi, pipeline tetap membuka/mengomentari GitHub Issue berlabel `scraper-alert` apabila ada sumber aktif berstatus `FAILED` atau `ANOMALY_QUARANTINED`.
