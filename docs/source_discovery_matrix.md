# Phase 1: Source Discovery & Reconnaissance Matrix

- **Waktu Inspeksi:** `2026-12-16` WIB (Asia/Jakarta)
- **Cakupan:** 11 sumber target (seluruh parameter tracking/UTM dibersihkan)
- **Kepatuhan Akses:** Seluruh inspeksi dilakukan via request HTTP standar tanpa autentikasi dan **tanpa melakukan bypass WAF, anti-bot, maupun kontrol akses**.

---

## 1. Matriks Penemuan Sumber (11 Target)

| `source_id` | `verified_endpoint` | `strategy` | `daily_granularity` | `historical_availability` | `auth_or_waf_risk` | `buy_vs_buyback_mapping_proof` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `logammulia` | `https://logammulia.com/harga-hari-ini/emas?tab=jual`<br>`https://logammulia.com/harga-hari-ini/emas?tab=beli`<br>`https://www.logammulia.com/id/harga-emas-hari-ini` (**semua HTTP 403**) | `BLOCKED (Akamai WAF)` — butuh keputusan user | Tidak dapat diverifikasi (HTTP 403) | Tidak dapat diverifikasi (HTTP 403) | **Tinggi — Akamai Edge WAF** (`HTTP 403 Access Denied`, header `Akamai-Grn`, `Reference #18.c5270472...`) | Belum terverifikasi langsung (HTTP 403). Secara semantik URL `?tab=jual` = harga jual Antam (`customer_buy`), `?tab=beli` = buyback Antam (`customer_buyback`), wajib verifikasi jika akses resmi tersedia. |
| `pegadaian` | 1. `GET https://pegadaian.co.id/gold/prices` (`200` JSON, Tabungan Emas spot)<br>2. `GET https://pegadaian.co.id/gold/prices/table` (`200` JSON, batangan 10 vendor)<br>3. `GET https://pegadaian.co.id/gold/prices/chart` (`200` JSON, grafik Tabungan Emas) | `json_api` (Direct JSON API, tanpa HTML scraping) | Harian (`tglBerlaku: 2026-12-16`). Tabungan Emas per `0.01g`; batangan multi-gram untuk 10 vendor (`GALERI 24`, `ANTAM`, `UBS`, `ANTAM MULIA RETRO`, `LOTUS ARCHI`, `UBS DISNEY`, `UBS ANNA`, `UBS ELSA`, `UBS MICKEY FULLBODY`, `BATIK SERIES`). Baris dengan `hargaJual == 0` berarti pecahan tidak tersedia (wajib di-skip). | **Ya (Tabungan Emas saja): 360 hari harian** (`2025-12-21` s/d `2026-12-16`) via `/gold/prices/chart` (5 preset: 7, 30, 90, 180, 360 hari; seri `jual` & `beli`). Tabel batangan tidak punya endpoint historis. | **Rendah** (HTTP 200 publik, tanpa auth/WAF) | **Perspektif merchant (2026-12-16):** `/gold/prices` `hargaJual = 22.570` / `0.01g` (`Rp 2.257.000/g`) > `hargaBeli = 21.890` / `0.01g` (`Rp 2.189.000/g`) ⇒ `hargaJual` → `customer_buy_price_idr`, `hargaBeli` → `customer_buyback_price_idr`. Di `/gold/prices/table`: `ANTAM 0.5g` `hargaJual = 1.306.000`, `hargaBeli = null` (sell-only). |
| `galeri24` | `GET https://galeri24.co.id/harga-emas` (`200` HTML Nuxt 3 SSR; payload terstruktur penuh di `<script id="__NUXT_DATA__">` → `data.goldPrice`, 111 baris) | `json_api` (ekstraksi JSON dari `__NUXT_DATA__`, tanpa CSS selector DOM) | Harian per vendor (`date` per baris — sebagian seri tidak update tiap hari, mis. `ANTAM BATIK` `2026-10-23`, `UBS MICKEY FULLBODY` `2026-12-15`). **Seluruh 19/19 kategori terverifikasi hadir** (111 baris). | **Tidak ada** — inspeksi seluruh bundle `/_nuxt/*.js` dan `__NUXT_DATA__` mengonfirmasi tidak ada hidden historical/chart endpoint. | **Rendah** (HTTP 200 publik, tanpa auth/WAF) | **Perspektif merchant (2026-12-16):** `GALERI 24` `0.5g` `sellingPrice = 1.224.000` (`customer_buy`) > `buybackPrice = 1.097.000` (`customer_buyback`); `LOTUS ARCHI` `1g` `2.354.000` vs `2.175.000`. **Kritis:** nilai `0` pada `sellingPrice` (`SENTRA BUYBACK`, `ANTAM BATIK`) atau `buybackPrice` (`BATIK SERIES`, `UBS DISNEY`, `BABY SERIES *`) berarti tidak tersedia ⇒ wajib dinormalisasi `0 -> None` sebelum validasi. |
| `hrtagold` | `GET https://hrtagold.id/api/v1/brandings/price/daily` (**hidden JSON API** ditemukan di chunk Next.js `/_next/static/chunks/0frxj43u3v7h3.js`, `200` JSON) | `json_api` (Direct JSON API) | Harian (`updated_date: 2026-12-16T08:20:43+07:00`), 2 seri aktif: `Gold` (17 denominasi: `0.1g`–`1000g`) & `Prime` (3 denominasi: `25g`+). | **Tidak ada** — inspeksi 18 Next.js chunks pada `/en/gold-price` hanya menemukan endpoint `price/daily`. | **Rendah** (HTTP 200 same-origin JSON publik, tanpa auth/WAF) | **2026-12-16:** `Gold` `1g` `price = 2.297.000` (`customer_buy`) > `buyback_price = 2.161.000` (`customer_buyback`); `Prime` `25g` `price = 56.550.000` > `buyback_price = 54.025.000`. |
| `anekalogam` | 1. Daily: `GET https://www.anekalogam.co.id/id` (`200` HTML)<br>2. Historical chart: `GET https://www.anekalogam.co.id/getgoldrate?_token=<csrf>&type=lmbaru` (`200` JSON dengan session cookie + `_token` dari `/id`) | `html_semantic` (daily spot & tabel Certicard) + `json_api` (historical chart) | Harian (spot `100g` & tabel pecahan Certicard Antam). | **Parsial & stale:** meski UI Highcharts menampilkan tombol `10y/5y/3y`, respons aktual `/getgoldrate?...&type=lmbaru` hanya mengembalikan **696 titik harian dari `2024-01-03` s/d `2026-06-19`** (1 seri harga jual LM baru; belum ter-update pasca Juni 2026 dan tidak sampai 2022). | **Rendah–Sedang** (`Server: cloudflare`, HTTP 200 tanpa challenge; endpoint chart butuh session cookie + CSRF `_token` dari halaman `/id`). | **Perspektif merchant (2026-12-16):** blok `.buy-sell-rate` `Harga Jual = Rp2.400.000` (`customer_buy`) > `Harga Beli = Rp2.170.000` (`customer_buyback`). |
| `sampoernagold` | 1. Daily: `GET https://sampoernagold.com/` (`200` HTML `table.table-emas`)<br>2. Historical: `GET https://sampoernagold.com/ajax/chart_daily_price?interval=all` (`200` JSON) | `html_semantic` (daily multi-gram) + `json_api` (historical 1g) | Harian multi-gram (`0.5g`, `1g`, dst.) via tabel ber-header semantik (`Emas (gr) \| Harga Jual (Rp) \| Harga Buyback (Rp)`). | **Ya (penuh sejak 2024):** `/ajax/chart_daily_price?interval=all` mengembalikan array `[unix_sec, price]` harian dari **`2024-01-16` WIB** (`1705338001`, Rp 1.120.000) hingga **`2026-12-16`** (`1797354001`, Rp 2.401.000) untuk harga jual `1g` saja (tanpa buyback historis). | **Rendah** (nginx publik HTTP 200, tanpa auth/WAF) | **Perspektif merchant (2026-12-16):** `table.table-emas` `1g` `Harga Jual = Rp 2.401.000` (`customer_buy`) > `Harga Buyback = Rp 2.306.000` (`customer_buyback`); `0.5g` `Rp 1.250.000` > `Rp 1.153.000`. |
| `indogold` | 1. CSRF/Session: `GET https://www.indogold.id/harga-emas-hari-ini` (`200` HTML)<br>2. Daily Table API: `POST https://www.indogold.id/harga-emas-hari-ini/tabel` dengan JSON `{"product": "IDG_33" \| "LM_1" \| "UBS_5"}` + header `X-CSRF-TOKEN` (`200` JSON)<br>*(Endpoint lama `/home/get_data_pricelist` + `simulasi-token` sudah usang/tidak ada di halaman)* | `json_api` (Laravel CSRF session + JSON POST) | Harian, multi-brand (`IDG_33`, `LM_1` Antam, `UBS_5` UBS), multi-denominasi & varian tahun cetak (`Tahun 2026`, `2025`, `2024`). | **Tidak ada** (spot/pricelist harian saja, tanpa grafik historis). | **Rendah** (HTTP 200 publik, butuh session cookie + `meta[name="csrf-token"]` Laravel). | **Perspektif konsumen (2026-12-16):** `LM_1` Tahun 2026 `0.5g` `harga = Rp 1.293.500` (`customer_buy`) > `harga_buyback = Rp 1.120.000` (`customer_buyback`); meta `1g` `Harga Beli Rp 2.484.000` > `Harga Jual/Buyback Rp 2.240.000`. |
| `lakuemas` | 1. Daily & CSRF: `GET https://lakuemas.com/harga` (`200` HTML)<br>2. Chart API: `POST https://lakuemas.com/api/get_buy` (`range`, `buy=buy`) & `POST https://lakuemas.com/api/get_sell` (`range`, `sell=sell`) dengan `X-CSRF-TOKEN` + cookie (`200` JSON) | `json_api` + `html_semantic` (body card; **dilarang baca `<meta name="description">`**) | Harian `1g` emas digital (buy & sell). | **Ya (granularitas menurun untuk rentang panjang):** `7 days` = 7 titik harian; `1 month` = 113 titik intraday/harian (`16-Nov-26` s/d `16-Dec-26`); `3 months` = 7 titik; `6 months` = 6 titik **bulanan**; `1 year` = **12 titik bulanan** (`Jan-2026` s/d `Dec-2026`, bukan harian 365 hari). | **Rendah** (nginx publik HTTP 200, butuh Laravel CSRF cookie + `X-CSRF-TOKEN` untuk POST `/api/get_*`). | **PERHATIAN — TRAP INVERSI META vs BODY (2026-12-16):** Di body HTML & JSON API (**perspektif konsumen**): `HARGA BELI EMAS HARI INI = IDR 2.226.000` (`/api/get_buy` latest `2.226.000` → `customer_buy_price_idr`) > `HARGA JUAL` (`/api/get_sell` → `2.153.000` → `customer_buyback_price_idr`). Sebaliknya, `<meta name="description">` menukar labelnya (`Harga Beli: 2.153.000, Harga Jual: 2.226.000`). Wajib ambil dari API/body! |
| `pluang` | `https://pluang.com/asset/gold` (**HTTP 403**) | `BLOCKED (Akamai WAF)` — butuh keputusan user | Tidak dapat diverifikasi (HTTP 403) | Tidak dapat diverifikasi (HTTP 403) | **Tinggi — Akamai Edge WAF** (`HTTP 403 Access Denied`, `Reference #18.dc010572...`) | Belum terverifikasi langsung (HTTP 403). |
| `treasury` | `POST https://webv2-api.treasury.id/api/v1/external/wp/gold/price` (**API aktif resmi dari `stat_obj` di `treasury.id`**, `200` JSON; body `{"start_date","end_date","type":"last_price"\|"daily","region":"id","assetType":"gold"}`)<br>*(Known API lama `POST https://api.treasury.id/api/v1/antigrvty/gold/rate` mengembalikan **HTTP 403 Forbidden** bahkan dengan `Origin`/`Referer`)* | `json_api` (Direct JSON POST) | Harian (`type: "last_price"`) dan intraday (`type: "daily"`, 26 titik/hari), `1g` emas digital. | **Ya — penuh 5 tahun harian!** Terverifikasi `2021-12-16` s/d `2026-12-16` mengembalikan **1.827 titik harian lengkap** (memuat `buy_price` & `sell_price` sekaligus). | **Rendah** pada `webv2-api.treasury.id` (HTTP 200 JSON tanpa auth); **Tinggi (`403`)** pada endpoint lama `api.treasury.id/api/v1/antigrvty/gold/rate`. | **Perspektif konsumen (2026-12-16 09:34 WIB):** `buy_price = 2.217.197` (`customer_buy_price_idr`) > `sell_price = 2.144.097` (`customer_buyback_price_idr`). |
| `sakumas` | `https://sakumas.asastapayment.com/` (**HTTP 522 / Timeout**) | `ORIGIN_DOWN (HTTP 522)` — tunda hingga origin aktif / ada domain resmi baru | Tidak dapat diverifikasi (HTTP 522) | Tidak dapat diverifikasi (HTTP 522) | **Origin Unreachable (`HTTP 522` Cloudflare Connection Timed Out)** saat inspeksi `2026-12-16`. | Belum terverifikasi (origin down). |

---

## 2. Verifikasi Kategori `galeri24` (19/19 Hadir di `__NUXT_DATA__`, Total 111 Baris)

Seluruh 19 kategori yang disyaratkan ditemukan di `data.goldPrice` pada halaman SSR `https://galeri24.co.id/harga-emas`:

| Kategori (`vendorName`) | Jumlah Baris | Contoh Sampel (`denomination`, `sellingPrice`, `buybackPrice`, `date`) | Catatan Normalisasi (`0 -> None`) |
| :--- | :---: | :--- | :--- |
| `GALERI 24` | 11 | `0.5g`: sell `1.224.000`, buyback `1.097.000` (`2026-12-16`) | Lengkap |
| `DINAR G24` | 3 | `1.06g`: sell `2.394.000`, buyback `2.306.000` (`2026-12-16`) | Lengkap (`product_type = coin_dinar`) |
| `BABY GALERI 24` | 9 | `0.001g`: sell `15.000`, buyback `10.000` (`2026-12-16`) | Lengkap |
| `ANTAM` | 9 | `0.5g`: sell `1.306.000`, buyback `1.087.000` (`2026-12-16`) | Lengkap |
| `UBS` | 10 | `0.5g`: sell `1.275.000`, buyback `1.087.000` (`2026-12-16`) | Lengkap |
| `ANTAM MULIA RETRO` | 9 | `0.5g`: sell `1.259.000`, buyback `1.087.000` (`2026-12-16`) | Lengkap |
| `ANTAM BATIK` | 5 | `0.5g`: sell `0`, buyback `1.164.000` (`2026-10-23`) | **Buyback-only** (`sellingPrice == 0 -> None`), tanggal tidak selalu harian |
| `ANTAM NON PEGADAIAN` | 9 | `0.5g`: sell `1.259.000`, buyback `1.036.000` (`2026-12-16`) | Lengkap |
| `LOTUS ARCHI` | 6 | `1g`: sell `2.354.000`, buyback `2.175.000` (`2026-12-16`) | Lengkap |
| `UBS DISNEY` | 5 | `0.1g`: sell `314.000`, buyback `0` (`2026-12-16`) | **Sell-only** (`buybackPrice == 0 -> None`) |
| `UBS ELSA` | 3 | `2g`: sell `4.688.000`, buyback `4.351.000` (`2026-12-16`) | Lengkap |
| `UBS ANNA` | 3 | `2g`: sell `4.688.000`, buyback `4.351.000` (`2026-12-16`) | Lengkap |
| `UBS MICKEY FULLBODY` | 3 | `2g`: sell `4.688.000`, buyback `4.351.000` (`2026-12-15`) | Tanggal seri tidak selalu update tiap hari |
| `LOTUS ARCHI GIFT` | 1 | `0.5g`: sell `1.283.000`, buyback `1.087.000` (`2026-12-16`) | Lengkap |
| `UBS HELLO KITTY` | 1 | `2g`: sell `4.688.000`, buyback `4.351.000` (`2026-12-16`) | Lengkap |
| `BABY SERIES TUMBUHAN` | 1 | `1.5g`: sell `4.171.000`, buyback `0` (`2026-12-16`) | **Sell-only** (`buybackPrice == 0 -> None`) |
| `BABY SERIES INVESTASI` | 1 | `1.5g`: sell `4.171.000`, buyback `0` (`2026-12-16`) | **Sell-only** (`buybackPrice == 0 -> None`) |
| `BATIK SERIES` | 10 | `0.02g`: sell `101.000`, buyback `0` (`2026-12-16`) | **Sell-only** (`buybackPrice == 0 -> None`) |
| `SENTRA BUYBACK` | 12 | `0.5g`: sell `0`, buyback `1.036.000` (`2026-12-16`) | **Buyback-only** (`sellingPrice == 0 -> None`) |

---

## 3. Ringkasan Ketersediaan Historis (Perencanaan `run_backfill.py` di Phase 2)

1. **`treasury`** — **5 tahun harian penuh** (`2021-12-16` s/d `2026-12-16`, **1.827 titik**), memuat `buy_price` & `sell_price`.
2. **`sampoernagold`** — **Harian sejak 2024** (`2024-01-16` s/d `2026-12-16`), harga jual `1g` saja (tanpa buyback historis).
3. **`pegadaian`** — **360 hari harian** (`2025-12-21` s/d `2026-12-16`), Tabungan Emas `0.01g` saja (`jual` & `beli`); batangan tidak ada endpoint historis.
4. **`anekalogam`** — **Parsial & stale** (`2024-01-03` s/d `2026-06-19`, **696 titik**), hanya 1 seri harga jual LM baru.
5. **`lakuemas`** — **1 bulan intraday/harian** (113 titik untuk `1 month`, 7 titik untuk `7 days`), sedangkan `6 months` & `1 year` teragregasi **bulanan** (6 dan 12 titik).
6. **`galeri24`, `hrtagold`, `indogold`** — **Hanya snapshot harian** (tidak ditemukan endpoint grafik/historis).

---

## 4. Opsi Teknis & Keputusan yang Dibutuhkan Sebelum Phase 2

Sebanyak **8 sumber** siap dibangun langsung di Phase 2/3 (`pegadaian`, `galeri24`, `hrtagold`, `anekalogam`, `sampoernagold`, `indogold`, `lakuemas`, `treasury`). Untuk **3 sumber bermasalah**, dibutuhkan konfirmasi keputusan Anda (tanpa melakukan bypass WAF/anti-bot):

1. **`logammulia` (`HTTP 403` Akamai Edge WAF):**
   - **Opsi A (Direkomendasikan sementara):** Tandai status `DISABLED_WAF_BLOCKED` di pipeline otomatis, dan gunakan harga Antam harian dari sumber resmi/distributor yang tidak diblokir (`galeri24`, `pegadaian`, `indogold`, `anekalogam`) sebagai proxy kompetitor Antam.
   - **Opsi B:** Sediakan akses resmi / API terotorisasi / snapshot HTML manual terkurasi jika data langsung dari `logammulia.com` wajib masuk.
2. **`pluang` (`HTTP 403` Akamai Edge WAF):**
   - **Opsi A (Direkomendasikan sementara):** Tandai status `DISABLED_WAF_BLOCKED` pada runner otomatis sambil tetap menyiapkan slot adapter & skema kontraknya.
   - **Opsi B:** Sediakan endpoint API resmi/partner atau akses terotorisasi jika tersedia.
3. **`sakumas` (`HTTP 522` Origin Down):**
   - **Opsi A (Direkomendasikan):** Tandai `DEFERRED_ORIGIN_DOWN` hingga server `sakumas.asastapayment.com` kembali merespons normal.
   - **Opsi B:** Informasikan jika Sakumas telah berpindah ke domain/URL resmi yang berbeda.
