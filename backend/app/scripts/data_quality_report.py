"""Reproducible offline fixture extraction, including bounded browser personalization.

Run: uv run python -m app.scripts.data_quality_report
No HTTP fetcher is constructed; browser requests are served only from fixture maps.
"""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.sources.pawfecthouse import build_adapter
from app.crawlers.sources.pawfecthouse.adapter import Adapter
from app.schemas.enums import DataOrigin
from app.schemas.extraction import DeepCrawlBudget

ROOT = Path(__file__).resolve().parents[2]
SETS = ("foundation", "pawfecthouse", "pawfecthouse_dynamic", "pawfecthouse_live")


def cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def is_known(value: object) -> bool:
    return value is not None and value != "unknown"


async def build_report() -> str:
    lines = [
        "# Fixture data quality report",
        "",
        "Reproduce from backend: `uv run python -m app.scripts.data_quality_report`.",
        "",
        "All extraction uses FixtureFetcher, including captured pages named pawfecthouse_live. "
        "Synthetic sets are fixture data; captured pages retain fixture origin. "
        "No live crawl or paid AI calls were made. Live: **0 / not run**.",
        "",
        "Gallery counts mean distinct extracted product image URLs, not downloaded/decoded assets. "
        "Physical completeness lists actual known fields; absent fields remain unknown. "
        "A single captured snapshot cannot establish review growth or cross-window comparability. "
        "Market values are merchant observations, never verified sales. "
        "Personalization uses the static/campaign extractor for static fixtures and the bounded browser extractor for the dynamic set, with fixture-only browser routing. "
        "Evidence counts are extracted references, not a claim of manual source verification.",
        "",
    ]
    round_found: list[str] = []
    for name in SETS:
        manifest = json.loads(
            (ROOT / "tests/fixtures" / name / "manifest.json").read_text(encoding="utf-8")
        )
        fetcher = FixtureFetcher(name, clock=lambda: datetime(2000, 1, 1, tzinfo=UTC))
        context = ExtractionContext(
            UUID(int=1), UUID(int=2), DataOrigin.FIXTURE, "fixture-audit", "0.2.0"
        )
        adapter = (
            build_adapter(fetcher, context)
            if name == "pawfecthouse_dynamic"
            else Adapter(fetcher, context)
        )
        lines += [
            f"## {name}",
            "",
            manifest["description"],
            "",
            "| Product / identity | Gallery | Physical known / missing | Market comparability | Personalization | Evidence / diagnostics |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        entries = [
            (url, entry)
            for url, entry in manifest["urls"].items()
            if entry["content_type"] == "text/html"
            and ("/products/" in url or name == "foundation")
        ]
        for url, _ in entries:
            product = await adapter.extract_product(url)
            personalization = await adapter.extract_personalization(
                url, DeepCrawlBudget(timeout_seconds=15)
            )
            spec = product.physical_spec
            fields = (
                "product_type",
                "material",
                "shape",
                "width_mm",
                "height_mm",
                "diameter_mm",
                "thickness_mm",
                "print_technology",
                "print_sides",
                "has_hanging_hole",
            )
            known = [
                f"{field}={getattr(spec, field)}"
                for field in fields
                if spec is not None and is_known(getattr(spec, field))
            ]
            if spec and spec.size_variants:
                known.append(
                    f"size_variants={len(spec.size_variants)} (variant measurements retained)"
                )
            missing = [
                field for field in fields if spec is None or not is_known(getattr(spec, field))
            ]
            if spec and spec.shape == "circle" and spec.material == "ceramic":
                round_found.append(f"{name}: {product.handle or url}")
            signals = product.market_signals
            market = (
                "unknown"
                if signals is None
                else (
                    f"price={signals.price} {signals.currency}; reviews={signals.review_count}; "
                    f"scope={signals.rating_scope}; claims={len(signals.sales_signals)}; "
                    "one snapshot, growth not comparable"
                )
            )
            evidence = len(product.evidence) + len(getattr(personalization, "evidence", []))
            evidenced_spec_fields = sum(
                bool(spec.field_evidence[field].evidence_ids)
                for field in fields
                if spec is not None
                and field in spec.field_evidence
                and is_known(getattr(spec, field))
            )
            known_spec_fields = sum(
                spec is not None and is_known(getattr(spec, field)) for field in fields
            )
            evidenced_images = sum(image.evidence_id is not None for image in product.images)
            field_paths = {
                item.field_path for item in product.evidence if item.field_path is not None
            }
            diagnostics = sorted(
                {d.code for d in product.diagnostics} | set(spec.warnings if spec else [])
            )
            values = [
                f"{product.title or 'unknown title'}; external_id={product.external_product_id}; URL={product.canonical_url}",
                len({image.source_url for image in product.images}),
                "; ".join(known) + "; unknown: " + ", ".join(missing),
                market,
                f"{personalization.coverage}; fields={len(personalization.fields)}; observed_paths={len(personalization.observed_paths)}; unexplored={personalization.unexplored_paths}",
                f"refs={evidence}; product_field_paths={len(field_paths)}; sourced_spec_fields={evidenced_spec_fields}/{known_spec_fields}; gallery_refs={evidenced_images}/{len(product.images)}; diagnostics={diagnostics}; extraction={product.extraction_status}",
            ]
            lines.append("| " + " | ".join(cell(v) for v in values) + " |")
        lines += ["", f"Product pages extracted: {len(entries)}.", ""]
    lines += [
        "## Round ornament and spec §4.2 coverage",
        "",
        "Round ceramic ornament fixtures exist: " + "; ".join(round_found) + ".",
        "",
        "| Required case | Existing fixture evidence / remaining gap |",
        "| --- | --- |",
        "| Round ceramic | pawfecthouse/ceramic.html and pawfecthouse_live/p-ceramic.html; dimensions in captured page carry conflict warnings |",
        "| Custom-shape acrylic | pawfecthouse/acrylic.html |",
        "| Missing specs | pawfecthouse/minimal.html |",
        "| Product duplicated across collections | pawfecthouse collection maps; discovery/persistence regression tests |",
        "| Conditional human/pet | pawfecthouse_dynamic/family_pets.html, bounded traversal; incomplete branches explicitly recorded |",
        "| Invalid purchase claim | captured pages have randomized social-proof placeholders; no standalone reusable invalid-claim product fixture |",
        "| Store-scoped rating | inline regression test in test_ratings_signals.py only; no reusable product fixture |",
        "| Blocked page | transport/access unit tests only; no mapped blocked-page product fixture |",
        "| Image rejection | mocked transport/image-policy tests only; no reusable rejected-image fixture scenario |",
        "",
        "P2B must add reusable explicit invalid purchase claim, store-scoped rating, blocked-page and rejected-image cases "
        "under tests/fixtures/pawfecthouse_p2, plus its dedicated round ceramic vertical-slice fixture. "
        "Existing ceramic captures do not verify supplier print geometry. "
        "No fixture result certifies live extraction, commercial demand, or production readiness.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    target = ROOT.parent / "docs/architecture/data-quality-report.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(asyncio.run(build_report()), encoding="utf-8", newline="\n")
    print(target)


if __name__ == "__main__":
    main()
