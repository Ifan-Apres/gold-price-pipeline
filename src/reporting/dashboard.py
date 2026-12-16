from collections import defaultdict
import json
import os
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


class DashboardGenerator:
    """Generates standalone interactive HTML dashboard (reports/index.html) from Parquet & daily summary."""

    PLOTLY_CDN = "https://cdn.plot.ly/plotly-2.35.2.min.js"

    def build_dashboard_payload(
        self,
        *,
        summary: dict[str, Any],
        parquet_path: Path,
    ) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        parquet_file = Path(parquet_path)
        if parquet_file.exists():
            rows = pq.read_table(parquet_file).to_pylist()

        price_date = summary["price_date"]

        hist_defs: dict[str, tuple[str, Any]] = {
            "treasury": (
                "Treasury Digital (1g)",
                lambda r: (
                    r.get("source_id") == "treasury"
                    and r.get("brand") == "PLATFORM_SPOT"
                    and r.get("series") == "REGULER"
                ),
            ),
            "pegadaian": (
                "Pegadaian Tabungan Emas (0.01g -> /g)",
                lambda r: (
                    r.get("source_id") == "pegadaian"
                    and r.get("brand") == "PLATFORM_SPOT"
                    and r.get("series") == "TABUNGAN_EMAS"
                ),
            ),
            "sampoernagold": (
                "Sampoerna Gold (1g)",
                lambda r: (
                    r.get("source_id") == "sampoernagold"
                    and r.get("brand") == "SAMPOERNA_GOLD"
                    and r.get("series") == "REGULER"
                    and float(r.get("weight_gram") or 0) == 1.0
                ),
            ),
            "anekalogam": (
                "Aneka Logam LM Baru (1g, s.d. 2026-06-19)",
                lambda r: (
                    r.get("source_id") == "anekalogam"
                    and r.get("brand") == "ANTAM"
                    and r.get("series") == "LM_BARU"
                    and float(r.get("weight_gram") or 0) == 1.0
                ),
            ),
            "lakuemas": (
                "Lakuemas Digital (1g)",
                lambda r: (
                    r.get("source_id") == "lakuemas"
                    and r.get("brand") == "PLATFORM_SPOT"
                    and r.get("series") == "REGULER"
                    and float(r.get("weight_gram") or 0) == 1.0
                ),
            ),
        }

        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        daily_rows: list[dict[str, Any]] = []

        for r in rows:
            if r.get("granularity") != "daily":
                continue

            for sid, (_, pred) in hist_defs.items():
                if pred(r):
                    buckets[sid].append(r)

            if r.get("price_date") == price_date:
                buy_pg = r.get("price_per_gram_buy_idr")
                buyback_pg = r.get("price_per_gram_buyback_idr")
                spread_pg = (
                    round(float(buy_pg) - float(buyback_pg), 2)
                    if buy_pg is not None and buyback_pg is not None
                    else None
                )
                daily_rows.append(
                    {
                        "source_id": r.get("source_id"),
                        "product_type": r.get("product_type"),
                        "brand": r.get("brand"),
                        "series": r.get("series"),
                        "weight_gram": r.get("weight_gram"),
                        "customer_buy_price_idr": r.get("customer_buy_price_idr"),
                        "customer_buyback_price_idr": r.get("customer_buyback_price_idr"),
                        "price_per_gram_buy_idr": buy_pg,
                        "price_per_gram_buyback_idr": buyback_pg,
                        "spread_per_gram_idr": spread_pg,
                        "spread_pct": r.get("spread_pct"),
                        "raw_label": r.get("raw_label"),
                    }
                )

        if not daily_rows:
            for item in summary.get("digital_gold_benchmark", {}).get("items", []):
                daily_rows.append(item)
            for item in summary.get("physical_1g_benchmark", {}).get("items", []):
                daily_rows.append(item)

        historical: dict[str, dict[str, Any]] = {}
        for sid, (label, _) in hist_defs.items():
            pts = sorted(buckets.get(sid, []), key=lambda x: str(x.get("price_date") or ""))
            historical[sid] = {
                "label": label,
                "dates": [p.get("price_date") for p in pts],
                "buy": [p.get("price_per_gram_buy_idr") for p in pts],
                "buyback": [p.get("price_per_gram_buyback_idr") for p in pts],
            }

        return {
            "meta": {
                "price_date": price_date,
                "generated_at_utc": summary.get("generated_at_utc"),
                "total_daily_records": summary.get("total_daily_records", len(daily_rows)),
                "alert_required": summary.get("alert_required", False),
                "total_parquet_rows": len(rows),
            },
            "historical": historical,
            "benchmarks": {
                "digital": summary.get("digital_gold_benchmark", {}),
                "physical": summary.get("physical_1g_benchmark", {}),
            },
            "brand_comparison": summary.get("brand_comparison", {}),
            "daily_rows": daily_rows,
            "health_matrix": summary.get("health_matrix", []),
            "historical_coverage": summary.get("historical_coverage", []),
            "historical_coverage_notes": summary.get("historical_coverage_notes", []),
        }

    def render_html(self, payload: dict[str, Any]) -> str:
        safe_json = json.dumps(payload, ensure_ascii=False, default=str).replace("</", "<\\/")
        price_date = payload.get("meta", {}).get("price_date", "")

        return f"""<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Gold Price Competitor Intelligence — {price_date} (WIB)</title>
  <script src="{self.PLOTLY_CDN}"></script>
  <style>
    :root {{
      --bg: #0b1120;
      --surface: #111827;
      --surface-2: #1e293b;
      --border: #2b384d;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --gold: #f59e0b;
      --gold-soft: rgba(245, 158, 11, 0.14);
      --green: #10b981;
      --red: #ef4444;
      --amber: #f59e0b;
      --blue: #38bdf8;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .container {{
      max-width: 1380px;
      margin: 0 auto;
      padding: 24px 20px 64px;
    }}
    .header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 16px;
      padding-bottom: 18px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 22px;
    }}
    .header h1 {{
      margin: 0 0 4px;
      font-size: 1.65rem;
      font-weight: 700;
      letter-spacing: -0.02em;
    }}
    .header .sub {{
      color: var(--muted);
      font-size: 0.9rem;
    }}
    .badges {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
    }}
    .pill {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 5px 12px;
      border-radius: 999px;
      font-size: 0.8rem;
      font-weight: 600;
      border: 1px solid var(--border);
      background: var(--surface-2);
    }}
    .pill.ok {{ color: var(--green); border-color: rgba(16,185,129,0.35); background: rgba(16,185,129,0.1); }}
    .pill.alert {{ color: var(--red); border-color: rgba(239,68,68,0.4); background: rgba(239,68,68,0.12); }}
    .pill.gold {{ color: var(--gold); border-color: rgba(245,158,11,0.35); background: var(--gold-soft); }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 14px;
      margin-bottom: 24px;
    }}
    .kpi-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
    }}
    .kpi-label {{
      font-size: 0.76rem;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
      margin-bottom: 6px;
    }}
    .kpi-value {{
      font-size: 1.32rem;
      font-weight: 700;
      color: var(--gold);
    }}
    .kpi-sub {{
      margin-top: 4px;
      font-size: 0.82rem;
      color: var(--muted);
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 20px;
      margin-bottom: 22px;
    }}
    .card-header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 14px;
    }}
    .card-header h2 {{
      margin: 0;
      font-size: 1.12rem;
      font-weight: 650;
    }}
    .controls {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
    }}
    .btn-group {{
      display: inline-flex;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 3px;
      gap: 2px;
    }}
    button.tab-btn {{
      background: transparent;
      border: none;
      color: var(--muted);
      padding: 5px 11px;
      border-radius: 6px;
      cursor: pointer;
      font-size: 0.82rem;
      font-weight: 600;
      transition: 0.15s ease;
    }}
    button.tab-btn:hover {{ color: var(--text); }}
    button.tab-btn.active {{
      background: var(--gold);
      color: #0b1120;
    }}
    .source-checks {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      font-size: 0.84rem;
      color: var(--muted);
      margin-bottom: 8px;
    }}
    .source-checks label {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      cursor: pointer;
    }}
    .chart-box {{
      width: 100%;
      height: 400px;
    }}
    .two-col {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(460px, 1fr));
      gap: 18px;
    }}
    .note-banner {{
      font-size: 0.82rem;
      color: var(--muted);
      background: var(--surface-2);
      border-left: 3px solid var(--gold);
      padding: 8px 12px;
      border-radius: 6px;
      margin-top: 10px;
    }}
    .filter-bar {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      margin-bottom: 12px;
      align-items: center;
    }}
    .filter-bar select, .filter-bar input {{
      background: var(--surface-2);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 7px 11px;
      font-size: 0.85rem;
    }}
    .table-wrap {{
      overflow-x: auto;
      max-height: 520px;
      border: 1px solid var(--border);
      border-radius: 10px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.84rem;
    }}
    th, td {{
      padding: 9px 11px;
      text-align: left;
      border-bottom: 1px solid var(--border);
      white-space: nowrap;
    }}
    th {{
      position: sticky;
      top: 0;
      background: var(--surface-2);
      color: var(--muted);
      font-weight: 650;
      font-size: 0.78rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      cursor: pointer;
      user-select: none;
    }}
    th.num, td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    tr:hover td {{ background: rgba(255, 255, 255, 0.025); }}
    .status-badge {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 0.75rem;
      font-weight: 700;
    }}
    .st-OK {{ background: rgba(16,185,129,0.16); color: var(--green); }}
    .st-PARTIAL {{ background: rgba(245,158,11,0.16); color: var(--amber); }}
    .st-FAILED, .st-ANOMALY_QUARANTINED {{ background: rgba(239,68,68,0.18); color: var(--red); }}
    .st-DISABLED_WAF_BLOCKED, .st-DEFERRED_ORIGIN_DOWN {{ background: rgba(148,163,184,0.16); color: var(--muted); }}
    @media (max-width: 760px) {{
      .two-col {{ grid-template-columns: 1fr; }}
      .chart-box {{ height: 340px; }}
    }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <div>
        <h1>Gold Price Competitor Intelligence</h1>
        <div class="sub" id="header-sub">Memuat data...</div>
      </div>
      <div class="badges" id="header-badges"></div>
    </div>

    <div class="kpi-grid" id="kpi-grid"></div>

    <!-- 1. Kurva Tren Historis -->
    <section class="card">
      <div class="card-header">
        <h2>1. Kurva Tren Historis Harga per Gram (IDR/g)</h2>
        <div class="controls">
          <div class="btn-group" id="history-range-btns">
            <button class="tab-btn" data-range="1M">1M</button>
            <button class="tab-btn" data-range="3M">3M</button>
            <button class="tab-btn" data-range="6M">6M</button>
            <button class="tab-btn" data-range="1Y">1Y</button>
            <button class="tab-btn" data-range="3Y">3Y</button>
            <button class="tab-btn active" data-range="5Y">5Y</button>
            <button class="tab-btn" data-range="ALL">ALL</button>
          </div>
          <div class="btn-group" id="history-side-btns">
            <button class="tab-btn active" data-side="buy">Beli / g</button>
            <button class="tab-btn" data-side="buyback">Buyback / g</button>
            <button class="tab-btn" data-side="both">Beli &amp; Buyback</button>
          </div>
        </div>
      </div>
      <div class="source-checks" id="history-source-checks"></div>
      <div id="chart-history" class="chart-box"></div>
      <div class="note-banner">
        Catatan historis: Seri <code>anekalogam</code> LM Baru berakhir pada <code>2026-06-19</code> dan dibiarkan apa adanya tanpa interpolasi;
        seri <code>sampoernagold</code> historis hanya memuat harga beli konsumen (<code>buyback=None</code>);
        <code>pegadaian</code> Tabungan Emas <code>0.01g</code> sudah dinormalisasi ke skala <code>1g</code>.
      </div>
    </section>

    <!-- 2. Perbandingan Kompetitor Hari Ini (Digital vs Fisik 1g) -->
    <section class="card">
      <div class="card-header">
        <h2>2. Benchmark Harga &amp; Spread/g Lintas Kompetitor Hari Ini</h2>
        <div class="controls">
          <div class="btn-group" id="segment-btns">
            <button class="tab-btn active" data-seg="digital">Emas Digital / Tabungan</button>
            <button class="tab-btn" data-seg="physical">Emas Batangan Fisik 1g Reguler</button>
          </div>
        </div>
      </div>
      <div class="two-col">
        <div id="chart-competitor-prices" class="chart-box"></div>
        <div id="chart-competitor-spread" class="chart-box"></div>
      </div>
    </section>

    <!-- 3. Komparasi Brand Utama Antar Distributor -->
    <section class="card">
      <div class="card-header">
        <h2>3. Komparasi Brand Utama 1g Antar Distributor (<code>source_id</code> Eksplisit)</h2>
        <div class="controls">
          <div class="btn-group" id="brand-btns">
            <button class="tab-btn active" data-brand="ANTAM">ANTAM</button>
            <button class="tab-btn" data-brand="UBS">UBS</button>
            <button class="tab-btn" data-brand="GALERI_24">GALERI_24</button>
          </div>
        </div>
      </div>
      <div id="chart-brands" class="chart-box"></div>
    </section>

    <!-- 4a. Tabel Interaktif Seluruh Pecahan & 19 Seri Galeri 24 -->
    <section class="card">
      <div class="card-header">
        <h2>4. Tabel Interaktif Seluruh Pecahan &amp; 19 Seri Galeri 24</h2>
        <div class="controls">
          <span class="pill gold" id="galeri24-coverage-pill">Galeri 24: -</span>
          <span class="pill" id="table-row-count">0 baris</span>
        </div>
      </div>
      <div class="controls" style="margin-bottom: 12px;" id="quick-filter-pills">
        <div class="btn-group">
          <button class="tab-btn active" data-preset="all">Semua Sumber</button>
          <button class="tab-btn" data-preset="galeri24">Galeri 24 (19 Seri)</button>
          <button class="tab-btn" data-preset="antam">ANTAM Semua Distributor</button>
          <button class="tab-btn" data-preset="ubs">UBS Semua Distributor</button>
          <button class="tab-btn" data-preset="digital">Emas Digital</button>
        </div>
      </div>
      <div class="filter-bar">
        <select id="filter-source"><option value="">Semua Source</option></select>
        <select id="filter-brand"><option value="">Semua Brand</option></select>
        <select id="filter-ptype"><option value="">Semua Tipe Produk</option></select>
        <input id="filter-search" type="search" placeholder="Cari series / raw_label / berat..." style="min-width: 240px;" />
      </div>
      <div class="table-wrap">
        <table id="all-rows-table">
          <thead>
            <tr>
              <th data-col="source_id">Source</th>
              <th data-col="product_type">Tipe</th>
              <th data-col="brand">Brand</th>
              <th data-col="series">Series</th>
              <th class="num" data-col="weight_gram">Berat (g)</th>
              <th class="num" data-col="customer_buy_price_idr">Beli (IDR)</th>
              <th class="num" data-col="customer_buyback_price_idr">Buyback (IDR)</th>
              <th class="num" data-col="price_per_gram_buy_idr">Beli / g</th>
              <th class="num" data-col="price_per_gram_buyback_idr">Buyback / g</th>
              <th class="num" data-col="spread_per_gram_idr">Spread / g</th>
              <th class="num" data-col="spread_pct">Spread %</th>
            </tr>
          </thead>
          <tbody></tbody>
        </table>
      </div>
    </section>

    <!-- 4b. Scraper Health Matrix -->
    <section class="card">
      <div class="card-header">
        <h2>5. Scraper Health Matrix &amp; Status 11 Sumber</h2>
      </div>
      <div class="table-wrap">
        <table id="health-matrix-table">
          <thead>
            <tr>
              <th>source_id</th>
              <th>Status</th>
              <th class="num">Valid</th>
              <th class="num">Quarantined</th>
              <th class="num">Latency (ms)</th>
              <th>Strategy</th>
              <th>Catatan / Error</th>
            </tr>
          </thead>
          <tbody></tbody>
        </table>
      </div>
    </section>
  </div>

  <script id="dashboard-data" type="application/json">{safe_json}</script>
  <script>
    const DATA = JSON.parse(document.getElementById("dashboard-data").textContent);

    const fmtIdr = (v) => (v === null || v === undefined) ? "-" : "Rp " + Math.round(Number(v)).toLocaleString("id-ID");
    const fmtPct = (v) => (v === null || v === undefined) ? "-" : Number(v).toFixed(2) + "%";
    const escHtml = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));

    const LAYOUT_BASE = {{
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(17,24,39,0.5)",
      font: {{ color: "#e2e8f0", size: 12 }},
      margin: {{ t: 38, r: 22, b: 56, l: 78 }},
      xaxis: {{ gridcolor: "#1e293b", zerolinecolor: "#334155" }},
      yaxis: {{ gridcolor: "#1e293b", zerolinecolor: "#334155", tickprefix: "Rp ", separatethousands: true }},
      legend: {{ orientation: "h", y: -0.2 }},
    }};

    function renderHeaderAndKpis() {{
      const meta = DATA.meta || {{}};
      document.getElementById("header-sub").textContent =
        `Tanggal Bisnis: ${{meta.price_date || "-"}} (WIB) • Generated UTC: ${{meta.generated_at_utc || "-"}} • Total Arsip Parquet: ${{(meta.total_parquet_rows || 0).toLocaleString("id-ID")}} baris`;

      const badges = document.getElementById("header-badges");
      const okCount = (DATA.health_matrix || []).filter((h) => h.status === "OK").length;
      badges.innerHTML = `
        <span class="pill ${{meta.alert_required ? "alert" : "ok"}}">${{meta.alert_required ? "ALERT REQUIRED" : "HEALTHY (" + okCount + "/11 Active OK)"}}</span>
        <span class="pill gold">${{meta.total_daily_records || 0}} Record Harian</span>
      `;

      const digHl = (DATA.benchmarks?.digital?.highlights) || {{}};
      const phyHl = (DATA.benchmarks?.physical?.highlights) || {{}};
      const kpis = [
        {{
          label: "Digital — Beli Termurah",
          val: fmtIdr(digHl.lowest_buy?.price_per_gram_buy_idr),
          sub: digHl.lowest_buy ? `${{digHl.lowest_buy.source_id}} (${{digHl.lowest_buy.series}})` : "-",
        }},
        {{
          label: "Digital — Buyback Tertinggi",
          val: fmtIdr(digHl.highest_buyback?.price_per_gram_buyback_idr),
          sub: digHl.highest_buyback ? `${{digHl.highest_buyback.source_id}} (${{digHl.highest_buyback.series}})` : "-",
        }},
        {{
          label: "Digital — Spread/g Tersempit",
          val: fmtIdr(digHl.narrowest_spread_per_gram?.spread_per_gram_idr),
          sub: digHl.narrowest_spread_per_gram ? `${{digHl.narrowest_spread_per_gram.source_id}} (${{fmtPct(digHl.narrowest_spread_per_gram.spread_pct)}})` : "-",
        }},
        {{
          label: "Fisik 1g — Beli Termurah",
          val: fmtIdr(phyHl.lowest_buy?.price_per_gram_buy_idr),
          sub: phyHl.lowest_buy ? `${{phyHl.lowest_buy.source_id}} (${{phyHl.lowest_buy.brand}})` : "-",
        }},
        {{
          label: "Fisik 1g — Buyback Tertinggi",
          val: fmtIdr(phyHl.highest_buyback?.price_per_gram_buyback_idr),
          sub: phyHl.highest_buyback ? `${{phyHl.highest_buyback.source_id}} (${{phyHl.highest_buyback.brand}})` : "-",
        }},
        {{
          label: "Median Pasar 1g (Digital / Fisik)",
          val: fmtIdr(digHl.median_buy_per_gram_idr),
          sub: `Fisik 1g Median: ${{fmtIdr(phyHl.median_buy_per_gram_idr)}}`,
        }},
      ];
      document.getElementById("kpi-grid").innerHTML = kpis.map((k) => `
        <div class="kpi-card">
          <div class="kpi-label">${{escHtml(k.label)}}</div>
          <div class="kpi-value">${{escHtml(k.val)}}</div>
          <div class="kpi-sub">${{escHtml(k.sub)}}</div>
        </div>
      `).join("");
    }}

    // --- 1. Historical Chart ---
    const HIST_COLORS = {{
      treasury: "#f59e0b",
      pegadaian: "#10b981",
      sampoernagold: "#38bdf8",
      anekalogam: "#a855f7",
      lakuemas: "#f43f5e",
    }};
    let histState = {{
      range: "5Y",
      side: "buy",
      sources: new Set(Object.keys(DATA.historical || {{}})),
    }};

    function initHistoryControls() {{
      const checksEl = document.getElementById("history-source-checks");
      checksEl.innerHTML = Object.entries(DATA.historical || {{}}).map(([sid, obj]) => `
        <label>
          <input type="checkbox" value="${{sid}}" checked />
          <span style="color:${{HIST_COLORS[sid] || '#fff'}};font-weight:600;">${{escHtml(obj.label)}}</span>
        </label>
      `).join("");
      checksEl.querySelectorAll("input").forEach((inp) => {{
        inp.addEventListener("change", () => {{
          if (inp.checked) histState.sources.add(inp.value);
          else histState.sources.delete(inp.value);
          renderHistoryChart();
        }});
      }});

      document.getElementById("history-range-btns").querySelectorAll("button").forEach((btn) => {{
        btn.addEventListener("click", () => {{
          document.querySelectorAll("#history-range-btns button").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          histState.range = btn.dataset.range;
          renderHistoryChart();
        }});
      }});
      document.getElementById("history-side-btns").querySelectorAll("button").forEach((btn) => {{
        btn.addEventListener("click", () => {{
          document.querySelectorAll("#history-side-btns button").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          histState.side = btn.dataset.side;
          renderHistoryChart();
        }});
      }});
    }}

    function cutoffDateStr(rangeKey, maxDateStr) {{
      if (rangeKey === "ALL" || !maxDateStr) return "1900-01-01";
      const d = new Date(maxDateStr + "T00:00:00Z");
      const daysMap = {{ "1M": 30, "3M": 90, "6M": 180, "1Y": 365, "3Y": 1095, "5Y": 1827 }};
      const delta = daysMap[rangeKey] || 1827;
      d.setUTCDate(d.getUTCDate() - delta);
      return d.toISOString().slice(0, 10);
    }}

    function renderHistoryChart() {{
      const maxDate = DATA.meta?.price_date || "2026-12-16";
      const cutoff = cutoffDateStr(histState.range, maxDate);
      const traces = [];

      for (const [sid, series] of Object.entries(DATA.historical || {{}})) {{
        if (!histState.sources.has(sid)) continue;
        const dates = [];
        const buyVals = [];
        const buybackVals = [];
        for (let i = 0; i < series.dates.length; i++) {{
          if (series.dates[i] >= cutoff) {{
            dates.push(series.dates[i]);
            buyVals.push(series.buy[i]);
            buybackVals.push(series.buyback[i]);
          }}
        }}
        const color = HIST_COLORS[sid] || "#cbd5e1";
        if (histState.side === "buy" || histState.side === "both") {{
          traces.push({{
            x: dates, y: buyVals, type: "scatter", mode: "lines",
            name: `${{sid}} (Beli/g)`,
            line: {{ color, width: 2 }},
            connectgaps: false,
          }});
        }}
        if ((histState.side === "buyback" || histState.side === "both") && buybackVals.some((v) => v !== null)) {{
          traces.push({{
            x: dates, y: buybackVals, type: "scatter", mode: "lines",
            name: `${{sid}} (Buyback/g)`,
            line: {{ color, width: 1.8, dash: "dot" }},
            connectgaps: false,
          }});
        }}
      }}

      Plotly.newPlot("chart-history", traces, {{
        ...LAYOUT_BASE,
        title: {{ text: `Tren Historis (${{histState.range}})`, font: {{ size: 14 }} }},
        hovermode: "x unified",
      }}, {{ responsive: true }});
    }}

    // --- 2. Competitor Benchmarks ---
    let activeSegment = "digital";
    function initSegmentControls() {{
      document.getElementById("segment-btns").querySelectorAll("button").forEach((btn) => {{
        btn.addEventListener("click", () => {{
          document.querySelectorAll("#segment-btns button").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          activeSegment = btn.dataset.seg;
          renderCompetitorCharts();
        }});
      }});
    }}

    function renderCompetitorCharts() {{
      const items = (DATA.benchmarks?.[activeSegment]?.items) || [];
      const labels = items.map((i) => `${{i.source_id}} (${{i.brand}} / ${{i.series}})`);

      Plotly.newPlot("chart-competitor-prices", [
        {{
          x: labels, y: items.map((i) => i.price_per_gram_buy_idr),
          type: "bar", name: "Beli / g", marker: {{ color: "#f59e0b" }},
        }},
        {{
          x: labels, y: items.map((i) => i.price_per_gram_buyback_idr),
          type: "bar", name: "Buyback / g", marker: {{ color: "#10b981" }},
        }},
      ], {{
        ...LAYOUT_BASE,
        barmode: "group",
        title: {{ text: "Harga Beli vs Buyback per Gram", font: {{ size: 13 }} }},
        margin: {{ ...LAYOUT_BASE.margin, b: 105 }},
      }}, {{ responsive: true }});

      const withSpread = items.filter((i) => i.spread_per_gram_idr !== null);
      const spLabels = withSpread.map((i) => `${{i.source_id}} (${{i.brand}})`);
      Plotly.newPlot("chart-competitor-spread", [
        {{
          x: spLabels,
          y: withSpread.map((i) => i.spread_per_gram_idr),
          text: withSpread.map((i) => fmtPct(i.spread_pct)),
          textposition: "outside",
          type: "bar",
          name: "Spread / g (IDR)",
          marker: {{ color: "#38bdf8" }},
        }},
      ], {{
        ...LAYOUT_BASE,
        title: {{ text: "Spread per Gram (IDR/g & %)", font: {{ size: 13 }} }},
        margin: {{ ...LAYOUT_BASE.margin, b: 105 }},
      }}, {{ responsive: true }});
    }}

    // --- 3. Brand Comparison ---
    let activeBrand = "ANTAM";
    function initBrandControls() {{
      document.getElementById("brand-btns").querySelectorAll("button").forEach((btn) => {{
        btn.addEventListener("click", () => {{
          document.querySelectorAll("#brand-btns button").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          activeBrand = btn.dataset.brand;
          renderBrandChart();
        }});
      }});
    }}

    function renderBrandChart() {{
      const bdata = DATA.brand_comparison?.[activeBrand] || {{ distributors: [] }};
      const dist = bdata.distributors || [];
      const labels = dist.map((d) => `${{d.source_id}} (${{d.series}})`);
      const medBuy = bdata.brand_median_buy_per_gram_idr;

      const traces = [
        {{
          x: labels, y: dist.map((d) => d.price_per_gram_buy_idr),
          type: "bar", name: "Beli / g", marker: {{ color: "#f59e0b" }},
        }},
        {{
          x: labels, y: dist.map((d) => d.price_per_gram_buyback_idr),
          type: "bar", name: "Buyback / g", marker: {{ color: "#10b981" }},
        }},
      ];
      const shapes = medBuy ? [{{
        type: "line", xref: "paper", x0: 0, x1: 1, y0: medBuy, y1: medBuy,
        line: {{ color: "#38bdf8", width: 2, dash: "dash" }},
      }}] : [];

      Plotly.newPlot("chart-brands", traces, {{
        ...LAYOUT_BASE,
        barmode: "group",
        title: {{ text: `Brand ${{activeBrand}} — Median Beli: ${{fmtIdr(medBuy)}}/g`, font: {{ size: 14 }} }},
        shapes,
      }}, {{ responsive: true }});
    }}

    // --- 4. Interactive Table + Galeri 24 19-Series + Health Matrix ---
    let tableState = {{ preset: "all", sortCol: "source_id", sortAsc: true }};

    function initTableControls() {{
      const rows = DATA.daily_rows || [];
      const g24Series = new Set(rows.filter((r) => r.source_id === "galeri24").map((r) => `${{r.brand}}/${{r.series}}`));
      document.getElementById("galeri24-coverage-pill").textContent = `Galeri 24: ${{g24Series.size}} seri aktif`;

      const fillSelect = (id, vals) => {{
        const sel = document.getElementById(id);
        [...new Set(vals)].sort().forEach((v) => {{
          const opt = document.createElement("option");
          opt.value = v;
          opt.textContent = v;
          sel.appendChild(opt);
        }});
      }};
      fillSelect("filter-source", rows.map((r) => r.source_id));
      fillSelect("filter-brand", rows.map((r) => r.brand));
      fillSelect("filter-ptype", rows.map((r) => r.product_type));

      ["filter-source", "filter-brand", "filter-ptype"].forEach((id) =>
        document.getElementById(id).addEventListener("change", renderAllRowsTable)
      );
      document.getElementById("filter-search").addEventListener("input", renderAllRowsTable);

      document.getElementById("quick-filter-pills").querySelectorAll("button").forEach((btn) => {{
        btn.addEventListener("click", () => {{
          document.querySelectorAll("#quick-filter-pills button").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          tableState.preset = btn.dataset.preset;
          renderAllRowsTable();
        }});
      }});

      document.querySelectorAll("#all-rows-table th[data-col]").forEach((th) => {{
        th.addEventListener("click", () => {{
          const col = th.dataset.col;
          if (tableState.sortCol === col) tableState.sortAsc = !tableState.sortAsc;
          else {{ tableState.sortCol = col; tableState.sortAsc = true; }}
          renderAllRowsTable();
        }});
      }});
    }}

    function renderAllRowsTable() {{
      const srcF = document.getElementById("filter-source").value;
      const brF = document.getElementById("filter-brand").value;
      const ptF = document.getElementById("filter-ptype").value;
      const q = document.getElementById("filter-search").value.trim().toLowerCase();

      let filtered = (DATA.daily_rows || []).filter((r) => {{
        if (tableState.preset === "galeri24" && r.source_id !== "galeri24") return false;
        if (tableState.preset === "antam" && r.brand !== "ANTAM") return false;
        if (tableState.preset === "ubs" && r.brand !== "UBS") return false;
        if (tableState.preset === "digital" && r.product_type !== "digital_gold" && !(r.source_id === "indogold" && r.brand === "INDOGOLD")) return false;
        if (srcF && r.source_id !== srcF) return false;
        if (brF && r.brand !== brF) return false;
        if (ptF && r.product_type !== ptF) return false;
        if (q) {{
          const hay = `${{r.source_id}} ${{r.brand}} ${{r.series}} ${{r.weight_gram}} ${{r.raw_label || ""}}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }}
        return true;
      }});

      const col = tableState.sortCol;
      const dir = tableState.sortAsc ? 1 : -1;
      filtered.sort((a, b) => {{
        const va = a[col];
        const vb = b[col];
        if (va === null || va === undefined) return 1;
        if (vb === null || vb === undefined) return -1;
        if (typeof va === "number" && typeof vb === "number") return (va - vb) * dir;
        return String(va).localeCompare(String(vb)) * dir;
      }});

      document.getElementById("table-row-count").textContent = `${{filtered.length}} baris`;
      document.querySelector("#all-rows-table tbody").innerHTML = filtered.map((r) => `
        <tr>
          <td><code>${{escHtml(r.source_id)}}</code></td>
          <td>${{escHtml(r.product_type)}}</td>
          <td>${{escHtml(r.brand)}}</td>
          <td>${{escHtml(r.series)}}</td>
          <td class="num">${{r.weight_gram}}</td>
          <td class="num">${{fmtIdr(r.customer_buy_price_idr)}}</td>
          <td class="num">${{fmtIdr(r.customer_buyback_price_idr)}}</td>
          <td class="num">${{fmtIdr(r.price_per_gram_buy_idr)}}</td>
          <td class="num">${{fmtIdr(r.price_per_gram_buyback_idr)}}</td>
          <td class="num">${{fmtIdr(r.spread_per_gram_idr)}}</td>
          <td class="num">${{fmtPct(r.spread_pct)}}</td>
        </tr>
      `).join("");
    }}

    function renderHealthMatrix() {{
      const rows = DATA.health_matrix || [];
      document.querySelector("#health-matrix-table tbody").innerHTML = rows.map((h) => `
        <tr>
          <td><code>${{escHtml(h.source_id)}}</code></td>
          <td><span class="status-badge st-${{escHtml(h.status)}}">${{escHtml(h.status)}}</span></td>
          <td class="num">${{h.valid_count}}</td>
          <td class="num">${{h.quarantined_count}}</td>
          <td class="num">${{Number(h.latency_ms || 0).toFixed(2)}}</td>
          <td><code>${{escHtml(h.fetch_strategy || "-")}}</code></td>
          <td>${{escHtml(h.error || "-")}}</td>
        </tr>
      `).join("");
    }}

    renderHeaderAndKpis();
    initHistoryControls();
    renderHistoryChart();
    initSegmentControls();
    renderCompetitorCharts();
    initBrandControls();
    renderBrandChart();
    initTableControls();
    renderAllRowsTable();
    renderHealthMatrix();
  </script>
</body>
</html>
"""

    def generate(
        self,
        *,
        summary: dict[str, Any],
        parquet_path: Path,
        output_path: Path,
    ) -> Path:
        payload = self.build_dashboard_payload(summary=summary, parquet_path=parquet_path)
        html = self.render_html(payload)
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".html.tmp")
        tmp.write_text(html, encoding="utf-8")
        os.replace(tmp, out)
        return out
