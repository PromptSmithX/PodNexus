"""Deterministic idea validation; unknown production facts require human review."""

import re
from typing import Literal

from pydantic import ValidationError

from app.creative.context import CreativeContext
from app.creative.geometry import in_safe, normalized, overlaps, polygon
from app.schemas.creative import ProductIdeaSpecV1, ValidationCheckV1, ValidationReportV1
from app.schemas.enums import IdeaPipelineStatus, TemplateStatus


def status(report: ValidationReportV1) -> IdeaPipelineStatus:
    failed = [c for c in report.checks if not c.passed]
    if any(c.severity == "error" for c in failed):
        return IdeaPipelineStatus.VALIDATION_FAILED
    return IdeaPipelineStatus.NEEDS_REVIEW if failed else IdeaPipelineStatus.REVIEW_READY


# Owner decision 2026-12-10: only these block an idea. Layout, asset-slot, personalization and
# readability findings are warnings; layer planning re-fits the layout to the Printify print area.
BLOCKING_CHECKS = frozenset({"schema", "evidence", "blank_pin", "reference_pin"})


def validate_spec(
    raw: object, context: CreativeContext, *, min_type_pt: float = 8
) -> ValidationReportV1:
    checks: list[ValidationCheckV1] = []

    def check(
        code: str,
        passed: bool,
        path: str,
        message: str,
        severity: Literal["error", "warning"] = "error",
    ) -> None:
        if code not in BLOCKING_CHECKS:
            severity = "warning"
        checks.append(
            ValidationCheckV1(
                code=code, passed=passed, severity=severity, path=path, message=message
            )
        )

    try:
        spec = raw if isinstance(raw, ProductIdeaSpecV1) else ProductIdeaSpecV1.model_validate(raw)
    except ValidationError as exc:
        for error in exc.errors(include_input=False, include_url=False):
            check("schema", False, ".".join(map(str, error["loc"])), str(error["type"]))
        return ValidationReportV1(checks=checks)
    check("schema", True, "", "Schema validated")
    check(
        "evidence",
        bool(spec.evidence_refs) and set(spec.evidence_refs) <= set(context.evidence_refs),
        "evidence_refs",
        "Evidence must be present and belong to the pinned manifest",
    )
    check(
        "blank_pin",
        spec.blank_revision_id == context.blank_revision_id,
        "blank_revision_id",
        "Blank revision is pinned",
    )
    check(
        "reference_pin",
        spec.market_reference_ids == [context.manifest_id],
        "market_reference_ids",
        "Manifest references are server assigned",
    )
    required_texts = [
        spec.title_en,
        spec.summary_vi,
        spec.target.niche,
        spec.target.recipient,
        spec.concept.story,
        spec.concept.selling_angle,
        spec.concept.difference,
        spec.art_direction.typography,
    ]
    check(
        "required_content",
        all(t.strip() for t in required_texts)
        and bool(spec.production.designer_checks)
        and bool(spec.asset_plan)
        and bool(spec.layout.zones),
        "",
        "Concept, motivation, novelty, assets, layout and human checks must be present",
    )
    fields = {f.key: f for f in spec.personalization.fields}
    check(
        "unique_fields",
        len(fields) == len(spec.personalization.fields),
        "personalization.fields",
        "Field keys must be unique",
    )
    edges: dict[str, set[str]] = {key: set() for key in fields}
    conditions = [(f.key, f.visible_when) for f in fields.values() if f.visible_when]
    conditions += [(d.field, d.visible_when) for d in spec.personalization.dependencies]
    for key, cond in conditions:
        assert cond is not None
        check(
            "dependency_reference",
            key in fields and cond.field in fields,
            key,
            "Conditions reference existing fields",
        )
        if key in edges:
            edges[key].add(cond.field)
    for f in fields.values():
        if f.repeat_by:
            other = fields.get(f.repeat_by)
            good = (
                other is not None
                and other.type == "integer_select"
                and other.min is not None
                and other.max is not None
                and 1 <= other.min <= other.max <= 100
            )
            check(
                "repeat_count",
                good,
                f.key,
                "Repeat count needs an integer field with explicit bounds in 1..100",
            )
            edges[f.key].add(f.repeat_by)
        if f.type == "integer_select":
            good = f.min is not None and f.max is not None and 1 <= f.min <= f.max <= 100
            check("count_bounds", good, f.key, "Count needs finite bounds in 1..100")
            if good:
                assert f.min is not None and f.max is not None
                if f.options is not None:
                    check(
                        "count_options",
                        set(range(f.min, f.max + 1)) == {o for o in f.options if type(o) is int},
                        f.key,
                        "Options must cover count bounds",
                    )
                covered = {
                    n
                    for v in spec.layout.layout_variants
                    for n in range(max(f.min, v.count_range[0]), min(f.max, v.count_range[1]) + 1)
                }
                check(
                    "layout_count_coverage",
                    covered == set(range(f.min, f.max + 1)),
                    "layout.layout_variants",
                    "Layout cases must cover every count",
                )
        if f.type == "text":
            check("text_max_length", f.max_length is not None, f.key, "Text requires max_length")
        if f.type == "enum":
            check("enum_options", bool(f.options), f.key, "Enum requires options")
    visiting: set[str] = set()
    visited: set[str] = set()

    def cycle(key: str) -> bool:
        if key in visiting:
            return True
        if key in visited:
            return False
        visiting.add(key)
        found = any(cycle(dep) for dep in edges.get(key, set()))
        visiting.remove(key)
        visited.add(key)
        return found

    check(
        "dependency_cycle",
        not any(cycle(key) for key in edges),
        "personalization",
        "No dependency cycles allowed",
    )
    for key, value in spec.personalization.defaults.items():
        default_field = fields.get(key)
        good = default_field is not None
        if default_field is not None:
            if default_field.options is not None:
                good = value in default_field.options and any(
                    type(value) is type(o) for o in default_field.options if o == value
                )
            if default_field.type == "text":
                good = (
                    isinstance(value, str)
                    and default_field.max_length is not None
                    and len(value) <= default_field.max_length
                )
            elif default_field.type == "integer_select":
                good = (
                    good
                    and type(value) is int
                    and default_field.min is not None
                    and default_field.max is not None
                    and default_field.min <= value <= default_field.max
                )
            elif default_field.type == "boolean":
                good = type(value) is bool
            elif default_field.type == "number":
                good = type(value) in {int, float}
        check(
            "invalid_default",
            good,
            "personalization.defaults." + key,
            "Default must match field type, options and bounds",
        )
    assets = {a.key for a in spec.asset_plan}
    check(
        "unique_assets",
        len(assets) == len(spec.asset_plan),
        "asset_plan",
        "Asset keys must be unique",
    )
    for key in [k for z in spec.layout.zones for k in z.asset_keys] + [
        k for f in fields.values() for k in f.layer_slots
    ]:
        check("asset_slot", key in assets, key, "Referenced asset key must exist")
    check(
        "unique_zones",
        len({z.id for z in spec.layout.zones}) == len(spec.layout.zones),
        "layout.zones",
        "Zone ids must be unique",
    )
    check(
        "layout_variants",
        all(
            1 <= v.count_range[0] <= v.count_range[1] <= 100 and bool(v.strategy.strip())
            for v in spec.layout.layout_variants
        ),
        "layout.layout_variants",
        "Count variants require valid bounds and strategy",
    )
    template = next(
        (
            t
            for t in context.templates
            if t.id == spec.layout.template_revision_id and t.region_key == spec.layout.print_region
        ),
        None,
    )
    known = (
        template is not None
        and template.geometry is not None
        and template.status == TemplateStatus.VERIFIED
    )
    check(
        "template_missing",
        known,
        "layout.template_revision_id",
        "Verified template required; concept only - not print-ready",
        "warning",
    )
    check(
        "normalized_coordinates",
        spec.layout.coordinate_system == "normalized_0_1",
        "layout.coordinate_system",
        "Idea zones use normalized coordinates",
    )
    for z in spec.layout.zones:
        check("zone_bounds", normalized(z.rect), z.id, "Zone must fit normalized [0,1] canvas")
        if template and template.geometry:
            geometry = template.geometry
            if geometry.safe:
                check(
                    "safe_region",
                    any(in_safe(z.rect, polygon(s, geometry)) for s in geometry.safe),
                    z.id,
                    "Zone must stay inside a safe region",
                )
            check(
                "exclusion",
                not any(overlaps(z.rect, polygon(s, geometry)) for s in geometry.exclusion),
                z.id,
                "Zone must avoid hanging holes and exclusions",
            )
    dims = context.blank.dimensions_mm
    width = dims.width or dims.diameter
    height = dims.height or dims.diameter
    for f in fields.values():
        if f.type != "text" or f.max_length is None:
            continue
        zones = [z for z in spec.layout.zones if set(f.layer_slots) & set(z.asset_keys)]
        check("text_layout_slot", bool(zones), f.key, "Text must map to a layout asset slot")
        if width is None or height is None:
            check(
                "physical_size_unknown",
                False,
                f.key,
                "Physical type size needs supplier dimensions",
                "warning",
            )
        elif zones:
            count = fields.get(f.repeat_by) if f.repeat_by else None
            maximum = count.max if count and count.max else 1
            # Conservative row packing, 0.6em character width and 1.2em line spacing.
            em_mm = min_type_pt * 25.4 / 72
            capacity = max(
                int(float(width) * z.rect[2] / (f.max_length * em_mm * 0.6))
                * int(float(height) * z.rect[3] / (em_mm * 1.2))
                for z in zones
            )
            check(
                "text_readability",
                capacity >= maximum,
                f.key,
                f"Long names at max count {maximum} need {min_type_pt:g}pt; restrict max count or enlarge text zone",
            )
    ip = re.search(
        r"\b(disney|mickey|pokemon|pikachu|marvel|harry potter|nike|star wars|copy of|replica of)\b",
        spec.model_dump_json(),
        re.I,
    )
    check(
        "ip_heuristic",
        ip is None,
        "concept",
        "Potential protected content requires human review",
        "warning",
    )
    return ValidationReportV1(checks=checks)
