from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from app.schemas.enums import DataOrigin, EvidenceMethod
from app.schemas.extraction import EvidenceItem


@dataclass(frozen=True)
class ExtractionContext:
    """Run identity supplied before parsing; evidence IDs belong to the adapter."""

    source_id: UUID
    crawl_run_id: UUID
    data_origin: DataOrigin
    parser_version: str
    selector_version: str

    def new_evidence(
        self,
        *,
        url: str,
        captured_at: datetime,
        method: EvidenceMethod,
        field_path: str | None = None,
        selector_or_json_path: str | None = None,
        raw_excerpt: str | None = None,
        raw_document_id: UUID | None = None,
        product_id: UUID | None = None,
    ) -> EvidenceItem:
        """Generate once, reference in outputs, then persist this exact UUID."""
        return EvidenceItem(
            id=uuid4(),
            source_id=self.source_id,
            crawl_run_id=self.crawl_run_id,
            data_origin=self.data_origin,
            parser_version=self.parser_version,
            url=url,
            captured_at=captured_at,
            method=method,
            field_path=field_path,
            selector_or_json_path=selector_or_json_path,
            raw_excerpt=raw_excerpt,
            raw_document_id=raw_document_id,
            product_id=product_id,
        )
