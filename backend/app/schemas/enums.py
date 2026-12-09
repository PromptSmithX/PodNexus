from enum import StrEnum


class AccessStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REVOKED = "revoked"


class DataOrigin(StrEnum):
    FIXTURE = "fixture"
    AUTHORIZED_LIVE = "authorized_live"
    AUTHORIZED_IMPORT = "authorized_import"


class ExtractionStatus(StrEnum):
    DISCOVERED = "discovered"
    PARTIAL = "partial"
    COMPLETE = "complete"
    FAILED = "failed"


class Coverage(StrEnum):
    NOT_ATTEMPTED = "not_attempted"
    PARTIAL = "partial"
    COMPLETE_FOR_OBSERVED_SCOPE = "complete_for_observed_scope"
    FAILED = "failed"


class RunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELED = "canceled"


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    RETRY_WAIT = "retry_wait"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELED = "canceled"


class CrawlLevel(StrEnum):
    DISCOVERY = "discovery"
    DETAIL = "detail"
    PERSONALIZATION = "personalization"


class JobType(StrEnum):
    DISCOVER_COLLECTION = "discover_collection"
    EXTRACT_PRODUCT = "extract_product"
    EXTRACT_PERSONALIZATION = "extract_personalization"


class ImageRole(StrEnum):
    HERO = "hero"
    LIFESTYLE = "lifestyle"
    SIZE_CHART = "size_chart"
    CUSTOMIZATION_EXAMPLE = "customization_example"
    PHYSICAL_DETAIL = "physical_detail"
    UNKNOWN = "unknown"


class DownloadStatus(StrEnum):
    NOT_ATTEMPTED = "not_attempted"
    METADATA_ONLY = "metadata_only"
    DOWNLOADED = "downloaded"
    FAILED = "failed"
    BLOCKED = "blocked"


class RatingScope(StrEnum):
    PRODUCT = "product"
    STORE = "store"
    UNKNOWN = "unknown"


class EvidenceMethod(StrEnum):
    JSON_LD = "json_ld"
    HTML = "html"
    RENDERED_DOM = "rendered_dom"
    AUTHORIZED_IMPORT = "authorized_import"
    FIXTURE = "fixture"
    DERIVED_RULE = "derived_rule"


class ProductType(StrEnum):
    ORNAMENT = "ornament"
    MUG = "mug"
    PLAQUE = "plaque"
    BLANKET = "blanket"
    T_SHIRT = "t_shirt"
    UNKNOWN = "unknown"


class Material(StrEnum):
    CERAMIC = "ceramic"
    ACRYLIC = "acrylic"
    WOOD = "wood"
    FABRIC = "fabric"
    UNKNOWN = "unknown"


class Shape(StrEnum):
    CIRCLE = "circle"
    RECTANGLE = "rectangle"
    HEART = "heart"
    CUSTOM = "custom"
    UNKNOWN = "unknown"
