# Daily Gold Price Competitor Summary — 2026-12-16 (WIB)

- **Generated (UTC):** `2026-12-16T03:20:33Z`
- **Total Daily Records:** `3`
- **Alert Status:** `ACTION REQUIRED`

---

## 1. Executive Snapshot & Benchmark 1 Gram (Apple-to-Apple)

### Segmen A: Emas Digital / Tabungan (3 item)

- **Median Pasar:** Beli `Rp 2.226.000/g` | Buyback `Rp 2.153.000/g`
- **Beli Termurah:** `src_a` (PLATFORM_SPOT / REGULER) — `Rp 2.217.000/g`
- **Buyback Tertinggi:** `src_c` (PLATFORM_SPOT / REGULER) — `Rp 2.189.000/g`
- **Spread/g Tersempit:** `src_c` (PLATFORM_SPOT / REGULER) — `Rp 68.000/g` (3.01%)
- **Spread/g Terlebar:** `src_a` (PLATFORM_SPOT / REGULER) — `Rp 73.000/g` (3.29%)

| `source_id` | Brand / Series | Unit | Beli / g | Buyback / g | Spread / g | Spread % |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `src_a` | PLATFORM_SPOT / REGULER | 1.0g | Rp 2.217.000 | Rp 2.144.000 | Rp 73.000 | 3.29% |
| `src_b` | PLATFORM_SPOT / REGULER | 1.0g | Rp 2.226.000 | Rp 2.153.000 | Rp 73.000 | 3.28% |
| `src_c` | PLATFORM_SPOT / REGULER | 1.0g | Rp 2.257.000 | Rp 2.189.000 | Rp 68.000 | 3.01% |

### Segmen B: Emas Batangan Fisik 1g Reguler (0 item)

- *Tidak ada data valid untuk segmen ini.*

| `source_id` | Brand / Series | Beli / g | Buyback / g | Spread / g | Spread % |
| :--- | :--- | :---: | :---: | :---: | :---: |

---

## 2. Komparasi Brand Utama (1g Fisik Reguler)

### Brand `ANTAM` — Median Beli: `-/g` | Median Buyback: `-/g`

| Distributor (`source_id`) | Series | Beli / g | Selisih vs Median | Buyback / g | Spread / g | Spread % |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |

### Brand `UBS` — Median Beli: `-/g` | Median Buyback: `-/g`

| Distributor (`source_id`) | Series | Beli / g | Selisih vs Median | Buyback / g | Spread / g | Spread % |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |

### Brand `GALERI_24` — Median Beli: `-/g` | Median Buyback: `-/g`

| Distributor (`source_id`) | Series | Beli / g | Selisih vs Median | Buyback / g | Spread / g | Spread % |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |

---

## 3. Pergerakan Harian (Day-over-Day / DoD)

| Segmen | `source_id` | Brand / Series | Tgl Pembanding | Beli / g | DoD Beli | Buyback / g | DoD Buyback |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| digital_gold | `src_a` | PLATFORM_SPOT / REGULER | N/A | Rp 2.217.000 | N/A | Rp 2.144.000 | N/A |
| digital_gold | `src_b` | PLATFORM_SPOT / REGULER | N/A | Rp 2.226.000 | N/A | Rp 2.153.000 | N/A |
| digital_gold | `src_c` | PLATFORM_SPOT / REGULER | N/A | Rp 2.257.000 | N/A | Rp 2.189.000 | N/A |

---

## 4. Scraper Health Matrix & Catatan Anomali

| `source_id` | Status | Valid | Quarantined | Latency (ms) | Strategy | Catatan / Error |
| :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| `logammulia` | `DISABLED_WAF_BLOCKED` | 0 | 0 | 0.00 | `-` | Blocked by Akamai Edge WAF (HTTP 403 Access Denied). Antam distributor prices covered via galeri24, pegadaian, indogold, and anekalogam. |
| `pluang` | `DISABLED_WAF_BLOCKED` | 0 | 0 | 0.00 | `-` | Blocked by Akamai Edge WAF (HTTP 403 Access Denied). No bypass attempted. |
| `sakumas` | `DEFERRED_ORIGIN_DOWN` | 0 | 0 | 0.00 | `-` | Deferred: origin server unreachable (Cloudflare HTTP 522 timeout). |
| `src_a` | `OK` | 1 | 0 | 0.08 | `json_api` | - |
| `src_b` | `OK` | 1 | 0 | 0.04 | `json_api` | - |
| `src_c` | `OK` | 1 | 0 | 0.03 | `json_api` | - |
| `src_rogue` | `ANOMALY_QUARANTINED` | 0 | 1 | 0.03 | `json_api` | All 1 records quarantined |
| `src_crash` | `FAILED` | 0 | 0 | 0.00 | `html_semantic` | RuntimeError: Simulated HTML structure failure |

### Cakupan & Catatan Historis (Database)

- anekalogam: chart historis /getgoldrate berakhir pada 2026-06-19 (gap pasca Juni 2026 dipertahankan tanpa interpolasi).
- sampoernagold: seri historis sejak 2024-01-16 hanya memuat harga jual 1g (buyback=None, spread=None).
- lakuemas: backfill 1M di-deduplikasi ke daily; backfill 6M/1Y ditandai terpisah sebagai granularity=monthly.
- treasury: benchmark historis 5 tahun harian penuh; baris anomali upstream 2026-05-25 (PRICE_INVERSION) dikarantina.

| `source_id` | Granularity | Rows | Min Date | Max Date |
| :--- | :--- | :---: | :---: | :---: |
| `src_a` | `daily` | 1 | 2026-12-16 | 2026-12-16 |
| `src_b` | `daily` | 1 | 2026-12-16 | 2026-12-16 |
| `src_c` | `daily` | 1 | 2026-12-16 | 2026-12-16 |
