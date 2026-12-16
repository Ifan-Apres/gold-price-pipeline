from pydantic import BaseModel

from src.core.base_scraper import BaseScraper
from src.core.config import PipelineSettings
from src.core.models import ScrapeStatus
from src.sources.anekalogam import AnekaLogamScraper
from src.sources.galeri24 import Galeri24Scraper
from src.sources.hrtagold import HrtaGoldScraper
from src.sources.indogold import IndoGoldScraper
from src.sources.lakuemas import LakuemasScraper
from src.sources.pegadaian import PegadaianScraper
from src.sources.sampoernagold import SampoernaGoldScraper
from src.sources.stubs import create_disabled_stubs
from src.sources.treasury import TreasuryScraper


class SourceSpec(BaseModel):
    source_id: str
    enabled: bool
    planned_status: ScrapeStatus
    supports_backfill: bool = False
    backfill_notes: str = ""
    primary_endpoint: str


SOURCE_CATALOG: dict[str, SourceSpec] = {
    "logammulia": SourceSpec(
        source_id="logammulia",
        enabled=False,
        planned_status=ScrapeStatus.DISABLED_WAF_BLOCKED,
        supports_backfill=False,
        backfill_notes="Akamai Edge WAF HTTP 403; Antam proxy via distributors",
        primary_endpoint="https://logammulia.com/harga-hari-ini/emas",
    ),
    "pegadaian": SourceSpec(
        source_id="pegadaian",
        enabled=True,
        planned_status=ScrapeStatus.OK,
        supports_backfill=True,
        backfill_notes="Tabungan Emas 0.01g daily chart up to 360 days via /gold/prices/chart",
        primary_endpoint="https://pegadaian.co.id/gold/prices",
    ),
    "galeri24": SourceSpec(
        source_id="galeri24",
        enabled=True,
        planned_status=ScrapeStatus.OK,
        supports_backfill=False,
        backfill_notes="Daily snapshot only via __NUXT_DATA__ (19 categories)",
        primary_endpoint="https://galeri24.co.id/harga-emas",
    ),
    "hrtagold": SourceSpec(
        source_id="hrtagold",
        enabled=True,
        planned_status=ScrapeStatus.OK,
        supports_backfill=False,
        backfill_notes="Daily snapshot only via /api/v1/brandings/price/daily",
        primary_endpoint="https://hrtagold.id/api/v1/brandings/price/daily",
    ),
    "anekalogam": SourceSpec(
        source_id="anekalogam",
        enabled=True,
        planned_status=ScrapeStatus.OK,
        supports_backfill=True,
        backfill_notes="Historical 2024-01-03 to 2026-06-19 via /getgoldrate (stale gap preserved, no imputation)",
        primary_endpoint="https://www.anekalogam.co.id/id",
    ),
    "sampoernagold": SourceSpec(
        source_id="sampoernagold",
        enabled=True,
        planned_status=ScrapeStatus.OK,
        supports_backfill=True,
        backfill_notes="Daily 1g sell-only since 2024-01-16 via /ajax/chart_daily_price?interval=all",
        primary_endpoint="https://sampoernagold.com/",
    ),
    "indogold": SourceSpec(
        source_id="indogold",
        enabled=True,
        planned_status=ScrapeStatus.OK,
        supports_backfill=False,
        backfill_notes="Daily multi-brand pricelist via CSRF + POST /harga-emas-hari-ini/tabel",
        primary_endpoint="https://www.indogold.id/harga-emas-hari-ini/tabel",
    ),
    "lakuemas": SourceSpec(
        source_id="lakuemas",
        enabled=True,
        planned_status=ScrapeStatus.OK,
        supports_backfill=True,
        backfill_notes="1M intraday deduplicated to daily; 6M/1Y explicitly tagged granularity=monthly",
        primary_endpoint="https://lakuemas.com/harga",
    ),
    "pluang": SourceSpec(
        source_id="pluang",
        enabled=False,
        planned_status=ScrapeStatus.DISABLED_WAF_BLOCKED,
        supports_backfill=False,
        backfill_notes="Akamai Edge WAF HTTP 403",
        primary_endpoint="https://pluang.com/asset/gold",
    ),
    "treasury": SourceSpec(
        source_id="treasury",
        enabled=True,
        planned_status=ScrapeStatus.OK,
        supports_backfill=True,
        backfill_notes="Primary 5-year daily benchmark via POST webv2-api.treasury.id",
        primary_endpoint="https://webv2-api.treasury.id/api/v1/external/wp/gold/price",
    ),
    "sakumas": SourceSpec(
        source_id="sakumas",
        enabled=False,
        planned_status=ScrapeStatus.DEFERRED_ORIGIN_DOWN,
        supports_backfill=False,
        backfill_notes="Origin down (Cloudflare HTTP 522 timeout)",
        primary_endpoint="https://sakumas.asastapayment.com/",
    ),
}


class SourceRegistry:
    """Registry managing registered source adapters with strict per-source isolation."""

    def __init__(self) -> None:
        self._adapters: dict[str, BaseScraper] = {}

    def register(self, adapter: BaseScraper) -> None:
        self._adapters[adapter.source_id] = adapter

    def get(self, source_id: str) -> BaseScraper:
        key = source_id.strip().lower()
        if key not in self._adapters:
            raise KeyError(f"Source '{source_id}' is not registered")
        return self._adapters[key]

    def has(self, source_id: str) -> bool:
        return source_id.strip().lower() in self._adapters

    def list_registered(self) -> list[BaseScraper]:
        return list(self._adapters.values())

    def list_catalog(self) -> list[SourceSpec]:
        return list(SOURCE_CATALOG.values())


def build_default_registry(settings: PipelineSettings | None = None) -> SourceRegistry:
    """Build registry with all 8 active adapters + 3 locked disabled/deferred stubs."""
    registry = SourceRegistry()
    for adapter in (
        PegadaianScraper(settings=settings),
        Galeri24Scraper(settings=settings),
        HrtaGoldScraper(settings=settings),
        TreasuryScraper(settings=settings),
        IndoGoldScraper(settings=settings),
        LakuemasScraper(settings=settings),
        SampoernaGoldScraper(settings=settings),
        AnekaLogamScraper(settings=settings),
    ):
        registry.register(adapter)
    for stub in create_disabled_stubs(settings):
        registry.register(stub)
    return registry
