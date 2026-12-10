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
    CANVAS = "canvas"
    POSTER = "poster"
    KEYCHAIN = "keychain"
    HOODIE = "hoodie"
    SWEATSHIRT = "sweatshirt"
    TANK_TOP = "tank_top"
    LONG_SLEEVE = "long_sleeve"
    SWIM_TRUNKS = "swim_trunks"
    SHORTS = "shorts"
    TOTE_BAG = "tote_bag"
    TOILETRY_BAG = "toiletry_bag"
    BACKPACK = "backpack"
    PILLOW = "pillow"
    PLUSH = "plush"
    PHONE_CASE = "phone_case"
    SOCKS = "socks"
    HAT = "hat"
    STICKER = "sticker"
    TUMBLER = "tumbler"
    WATER_BOTTLE = "water_bottle"
    APRON = "apron"
    TOWEL = "towel"
    DOORMAT = "doormat"
    PUZZLE = "puzzle"
    NOTEBOOK = "notebook"
    MOUSE_PAD = "mouse_pad"
    JEWELRY = "jewelry"
    PET_ACCESSORY = "pet_accessory"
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


class OpportunityStatus(StrEnum):
    SCORED = "scored"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class AnalysisStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INVALID = "invalid"


class ObservationBasis(StrEnum):
    OBSERVED = "observed"
    INFERRED = "inferred"
    UNKNOWN = "unknown"
    HUMAN_VERIFIED = "human_verified"
    CONFLICT = "conflict"


class SupplierApproval(StrEnum):
    CANDIDATE = "candidate"
    APPROVED = "approved"
    SUSPENDED = "suspended"


class Availability(StrEnum):
    AVAILABLE = "available"
    LIMITED = "limited"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


class TemplateStatus(StrEnum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    TEMPLATE_UNKNOWN = "template_unknown"


class ImportStatus(StrEnum):
    PREVIEWED = "previewed"
    COMMITTED = "committed"
    FAILED = "failed"
    DISCARDED = "discarded"


class MatchStatus(StrEnum):
    EXACT_VERIFIED = "exact_verified"
    COMPATIBLE_WITH_CHANGES = "compatible_with_changes"
    CANDIDATE_UNVERIFIED = "candidate_unverified"
    INCOMPATIBLE = "incompatible"


class MatchReviewStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class SourcingStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class IdeaPipelineStatus(StrEnum):
    DRAFT = "draft"
    VALIDATION_FAILED = "validation_failed"
    NEEDS_REVIEW = "needs_review"
    REVIEW_READY = "review_ready"
    SOURCING_REQUIRED = "sourcing_required"


class IdeaReviewDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_CHANGES = "needs_changes"
    SAVED = "saved"


class IdeaReviewStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_CHANGES = "needs_changes"
    SAVED = "saved"


class VisualRole(StrEnum):
    CONCEPT_ARTWORK = "concept_artwork"
    PRODUCT_MOCKUP = "product_mockup"


class WorkflowMode(StrEnum):
    FIXTURE = "fixture"
    LIVE = "live"


class ProviderProfile(StrEnum):
    MOCK = "mock"
    CONFIGURED = "configured"


class WorkflowStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PARTIAL = "partial"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELED = "canceled"


class StageName(StrEnum):
    SELECT_CANDIDATES = "select_candidates"
    ENRICH = "enrich"
    MATCH_BLANK = "match_blank"
    PROPOSE = "propose"
    VALIDATE = "validate"
    PLAN_ARTWORK = "plan_artwork"
    EXECUTE_ARTWORK = "execute_artwork"
    COMPOSE_QA = "compose_qa"
    EXPORT_PACKAGE = "export_package"
    GENERATE_VISUAL = "generate_visual"
    VISUAL_QA = "visual_qa"
    PUBLISH_TO_REVIEW_FEED = "publish_to_review_feed"


class StageState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    RETRY_WAIT = "retry_wait"
    SUCCEEDED = "succeeded"
    SKIPPED = "skipped"
    BLOCKED = "blocked"
    FAILED = "failed"
    CANCELED = "canceled"
    AMBIGUOUS = "ambiguous"


class CostStatus(StrEnum):
    ACTUAL = "actual"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"


class ReservationStatus(StrEnum):
    RESERVED = "reserved"
    CONSUMED = "consumed"
    RELEASED = "released"
    UNCERTAIN = "uncertain"


class RunProfile(StrEnum):
    LEGACY = "legacy"
    OFFLINE = "offline"
    PILOT = "pilot"
    DAILY = "daily"


class PipelineKind(StrEnum):
    LEGACY = "legacy"
    LAYER_FIRST = "layer_first"


class MarketMode(StrEnum):
    EXISTING = "existing"
    REFRESH_AUTHORIZED = "refresh_authorized"


class BlockerCode(StrEnum):
    BLOCKED_NO_CREDENTIALS = "BLOCKED_NO_CREDENTIALS"
    BLOCKED_SOURCE_PERMISSION = "BLOCKED_SOURCE_PERMISSION"
    BLOCKED_MUSE_AUTH = "BLOCKED_MUSE_AUTH"
    BLOCKED_MUSE_CAPABILITY = "BLOCKED_MUSE_CAPABILITY"
    BLOCKED_BUDGET = "BLOCKED_BUDGET"
    BLOCKED_NO_MATCH = "BLOCKED_NO_MATCH"
    BLOCKED_GEOMETRY = "BLOCKED_GEOMETRY"
    BLOCKED_RIGHTS = "BLOCKED_RIGHTS"
    WAITING_LAYRA_IMPORT = "WAITING_LAYRA_IMPORT"
