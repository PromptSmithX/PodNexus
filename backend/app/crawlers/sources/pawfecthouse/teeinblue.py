import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import JsonValue

from app.crawlers.base.context import ExtractionContext
from app.crawlers.parsing.document import Document
from app.schemas.enums import Coverage, EvidenceMethod
from app.schemas.extraction import (
    EvidenceItem,
    PersonalizationField,
    PersonalizationOption,
    PersonalizationResult,
)

TEEINBLUE_CDN_BASE = "https://cdn.teeinblue.com/"
TEEINBLUE_CAMPAIGN_URL_TEMPLATE = (
    "https://api.teeinblue.com/api/merchant/campaigns/{product_id}.json?shop={shop}"
)

_PRODUCT_ID_PATTERNS = (
    re.compile(r'"productId"\s*:\s*(\d+)'),
    re.compile(r'ShopifyAnalytics\.meta\.product\s*=\s*\{[^}]*?"id"\s*:\s*(\d+)', re.DOTALL),
)
_SHOP_PATTERNS = (
    re.compile(r'Shopify\.shop\s*=\s*["\']([A-Za-z0-9._-]+\.myshopify\.com)["\']'),
    re.compile(r'"shop"\s*:\s*["\']([A-Za-z0-9._-]+\.myshopify\.com)["\']'),
)
_DIVIDER_RE = re.compile(r"^[-_=*\s.]+$")
_REPEAT_INDEX_RE = re.compile(r"#(\d+)\b")
_NUMBER_OF_RE = re.compile(r"number\s+of\s+([A-Za-z]+)", re.IGNORECASE)
_IRREGULAR_SINGULARS = {
    "women": "woman",
    "men": "man",
    "children": "child",
    "people": "person",
    "persons": "person",
    "mice": "mouse",
    "feet": "foot",
    "teeth": "tooth",
}


def _slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return cleaned or "field"


def _dedupe_key(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "", text.lower())
    return cleaned or "field"


def _escape_field_key(key: str) -> str:
    return key.replace("%", "%25").replace("[", "%5B").replace("]", "%5D")


def _cdn_url(path: str | None) -> str | None:
    if not path:
        return None
    if path.startswith(("http://", "https://")):
        return path
    return f"{TEEINBLUE_CDN_BASE}{path.lstrip('/')}"


def _extract_group_noun(template_label: str | None) -> str:
    if not template_label:
        return "item"
    match = _NUMBER_OF_RE.search(template_label)
    if not match:
        return "item"
    word = match.group(1).lower()
    if word in _IRREGULAR_SINGULARS:
        return _IRREGULAR_SINGULARS[word]
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss") and len(word) > 2:
        return word[:-1]
    return word


def _canonical_field_key(
    layer: dict[str, Any],
    label_raw: str,
    cc_by_id: dict[int, dict[str, Any]],
) -> str:
    idx_match = _REPEAT_INDEX_RE.search(label_raw)
    if idx_match is None:
        return _slugify(label_raw)

    idx = idx_match.group(1)
    cid = layer.get("clipart") or layer.get("grouped_clipart")
    cc = cc_by_id.get(cid) if isinstance(cid, int) else None
    cc_name = str(cc.get("name") or "").lower() if cc else ""

    if cc_name.endswith("-hair") or "-hair-" in cc_name:
        return f"choose_hairstyle_{idx}"
    if cc_name.endswith("-drink") or "-drink-" in cc_name:
        return f"choose_drink_{idx}"
    if "top-options" in cc_name or "-outfit" in cc_name:
        return f"choose_outfit_option_{idx}"
    if cc_name.endswith("-wings") or "-wings-" in cc_name:
        return f"add_wings_{idx}"
    if layer.get("type") == "text" and "name" in label_raw.lower():
        return f"enter_name_{idx}"

    stem = _slugify(_REPEAT_INDEX_RE.sub("", label_raw)).replace("hair_style", "hairstyle")
    return f"{stem}_{idx}"


def extract_teeinblue_campaign_url(document: Document) -> str | None:
    """Locate the Shopify shop and product ID in product HTML and build the Teeinblue campaign URL."""
    html = document.result.content.decode("utf-8", errors="replace")
    product_id: str | None = None
    for pattern in _PRODUCT_ID_PATTERNS:
        match = pattern.search(html)
        if match:
            product_id = match.group(1)
            break
    if not product_id:
        return None

    shop: str | None = None
    for pattern in _SHOP_PATTERNS:
        match = pattern.search(html)
        if match:
            shop = match.group(1)
            break
    if not shop:
        return None

    return TEEINBLUE_CAMPAIGN_URL_TEMPLATE.format(product_id=product_id, shop=shop)


def _is_skipped_layer(layer: dict[str, Any]) -> bool:
    layer_type = layer.get("type")
    if layer_type in ("static-photo", "group", None):
        return True
    if layer.get("customization_type") in ("no_customization", "linked"):
        return True
    if layer.get("visible") is False:
        return True
    if layer_type == "clipart" and (
        layer.get("form_type") != "clipart" or not str(layer.get("form_label") or "").strip()
    ):
        # Fixed artwork (backgrounds, decorations): not a customer-facing field.
        return True
    if layer_type == "additional-option":
        label = str(layer.get("form_label") or "").strip()
        if not label or _DIVIDER_RE.fullmatch(label):
            return True
    return False


def _layer_label(layer: dict[str, Any]) -> str:
    raw = layer.get("form_label") or layer.get("name") or layer.get("id") or "field"
    return str(raw).strip()


def _resolve_clipart_options(
    layer: dict[str, Any],
    cc_by_id: dict[int, dict[str, Any]],
    children_by_parent: dict[int, list[dict[str, Any]]],
) -> tuple[str, list[PersonalizationOption], str, dict[str, JsonValue]]:
    layer_type = layer.get("type")
    display_type: str | None = None
    options: list[PersonalizationOption] = []
    dep_aliases: dict[str, JsonValue] = {}

    if layer_type in ("clipart-category", "clipart"):
        cat_id = layer.get("clipart")
        cc = cc_by_id.get(cat_id) if isinstance(cat_id, int) else None
        if cc is not None:
            display_type = cc.get("display_type")
            for idx, opt in enumerate(cc.get("options") or []):
                val = opt.get("name") or opt.get("id") or opt.get("url")
                if val is None:
                    continue
                options.append(
                    PersonalizationOption(
                        value_raw=val,
                        label_raw=opt.get("name"),
                        position=idx,
                        thumbnail_ref=_cdn_url(opt.get("thumbnail")),
                    )
                )
                for raw_ref in (opt.get("url"), opt.get("id"), opt.get("name")):
                    if raw_ref is not None:
                        dep_aliases[str(raw_ref)] = val
    elif layer_type == "group-clipart-categories":
        group_id = layer.get("grouped_clipart")
        children = children_by_parent.get(group_id, []) if isinstance(group_id, int) else []
        parent_cc = cc_by_id.get(group_id) if isinstance(group_id, int) else None
        if parent_cc is not None:
            display_type = parent_cc.get("display_type")
        if children:
            if display_type is None:
                display_type = children[0].get("display_type")
            for idx, child in enumerate(children):
                val = child.get("name") or child.get("id")
                if val is None:
                    continue
                options.append(
                    PersonalizationOption(
                        value_raw=val,
                        label_raw=child.get("name"),
                        position=idx,
                        thumbnail_ref=_cdn_url(child.get("thumbnail")),
                    )
                )
                for raw_ref in (child.get("id"), child.get("name")):
                    if raw_ref is not None:
                        dep_aliases[str(raw_ref)] = val
        elif parent_cc is not None:
            for idx, opt in enumerate(parent_cc.get("options") or []):
                val = opt.get("name") or opt.get("id") or opt.get("url")
                if val is None:
                    continue
                options.append(
                    PersonalizationOption(
                        value_raw=val,
                        label_raw=opt.get("name"),
                        position=idx,
                        thumbnail_ref=_cdn_url(opt.get("thumbnail")),
                    )
                )
                for raw_ref in (opt.get("url"), opt.get("id"), opt.get("name")):
                    if raw_ref is not None:
                        dep_aliases[str(raw_ref)] = val

    if display_type == "dropdown":
        mapped_type = "select"
    elif display_type == "text":
        mapped_type = "radio"
    else:
        mapped_type = "image_choice"

    status = "complete" if options else "not_observed"
    return mapped_type, options, status, dep_aliases


@dataclass
class _FieldAccumulator:
    key: str
    label_raw: str
    field_type: str
    required: bool | None = None
    max_length: int | None = None
    constraints: dict[str, JsonValue] = field(default_factory=dict)
    options_by_val: dict[str, PersonalizationOption] = field(default_factory=dict)
    dep_aliases: dict[str, JsonValue] = field(default_factory=dict)
    options_status: str = "not_observed"
    has_options: bool = False
    templates_seen: list[str] = field(default_factory=list)
    dependencies: list[dict[str, Any] | None] = field(default_factory=list)
    inferred_options: bool = False
    json_paths: list[str] = field(default_factory=list)
    index: int | None = None
    repeat_by: str | None = None
    parent_group: str | None = None


def parse_teeinblue_campaign(
    raw_bytes: bytes,
    campaign_url: str,
    context: ExtractionContext,
    captured_at: datetime,
) -> PersonalizationResult:
    """Parse a Teeinblue campaign JSON payload into a PersonalizationResult."""
    payload: dict[str, Any] = json.loads(raw_bytes.decode("utf-8"))
    config = payload.get("config") or {}
    has_live_preview: bool | None = (
        bool(config["show_preview"]) if "show_preview" in config else None
    )

    clipart_categories: list[dict[str, Any]] = payload.get("clipart_categories") or []
    cc_by_id: dict[int, dict[str, Any]] = {
        cc["id"]: cc for cc in clipart_categories if isinstance(cc, dict) and "id" in cc
    }
    children_by_parent: dict[int, list[dict[str, Any]]] = {}
    for cc in clipart_categories:
        if isinstance(cc, dict) and cc.get("parent_id") is not None:
            children_by_parent.setdefault(cc["parent_id"], []).append(cc)

    fields: list[PersonalizationField] = []
    evidence: list[EvidenceItem] = []
    observed_paths: list[str] = []
    unexplored_paths: list[str] = []
    unmapped_types: set[str] = set()

    artworks: list[dict[str, Any]] = payload.get("artworks") or []
    for aw_idx, aw in enumerate(artworks):
        templates: list[dict[str, Any]] = aw.get("data") or []
        named_templates = [
            t for t in templates if isinstance(t, dict) and t.get("name") not in (None, "")
        ]
        has_template_chooser = len(named_templates) > 1
        template_key = "template" if aw_idx == 0 else f"template_{aw_idx + 1}"
        group_noun = "item"

        if has_template_chooser:
            ts = aw.get("template_settings") or {}
            t_label = str(ts.get("label") or "").strip() or "Choose Template"
            group_noun = _extract_group_noun(t_label)
            t_type = str(ts.get("display_type") or "radio")
            t_options = [
                PersonalizationOption(
                    value_raw=str(t["name"]),
                    label_raw=str(t["name"]),
                    position=idx,
                )
                for idx, t in enumerate(named_templates)
            ]
            t_ev = context.new_evidence(
                url=campaign_url,
                captured_at=captured_at,
                method=EvidenceMethod.JSON_LD,
                field_path=f"personalization.fields[{_escape_field_key(template_key)}]",
                selector_or_json_path=f"teeinblue_campaign_json: artworks[{aw_idx}].data",
                raw_excerpt=json.dumps(
                    {"label": t_label, "templates": [t["name"] for t in named_templates]}
                )[:2000],
            )
            evidence.append(t_ev)
            fields.append(
                PersonalizationField(
                    field_id=f"aw-{aw.get('id', aw_idx)}-template",
                    key=template_key,
                    label_raw=t_label,
                    type=t_type,
                    required=True,
                    options=t_options,
                    options_status="complete",
                    observed_in_path=f"artworks[{aw_idx}].template_settings",
                    evidence_ids=[t_ev.id],
                )
            )
            for t in named_templates:
                observed_paths.append(f"{template_key}={t['name']}")

        # Pass 1: map every active layer ID to its canonical field key
        layer_id_to_field_key: dict[str, str] = {}
        used_keys: dict[str, str] = {}
        for t in templates:
            if not isinstance(t, dict):
                continue
            for layer in t.get("layers") or []:
                if not isinstance(layer, dict) or _is_skipped_layer(layer):
                    continue
                lbl = _layer_label(layer)
                dkey = _dedupe_key(lbl)
                if dkey not in used_keys:
                    fkey = _canonical_field_key(layer, lbl, cc_by_id)
                    if fkey in used_keys.values():
                        fkey = f"{fkey}_{len(used_keys) + 1}"
                    used_keys[dkey] = fkey
                if layer.get("id"):
                    layer_id_to_field_key[str(layer["id"])] = used_keys[dkey]

        # Pass 2: aggregate layers into deduplicated fields
        accumulators: dict[str, _FieldAccumulator] = {}
        for t_idx, t in enumerate(templates):
            if not isinstance(t, dict):
                continue
            t_name = str(t["name"]) if t.get("name") not in (None, "") else None
            for l_idx, layer in enumerate(t.get("layers") or []):
                if not isinstance(layer, dict) or _is_skipped_layer(layer):
                    continue

                lbl = _layer_label(layer)
                dkey = _dedupe_key(lbl)
                fkey = used_keys[dkey]
                layer_type = str(layer.get("type") or "unknown")
                json_path = f"artworks[{aw_idx}].data[{t_idx}].layers[{l_idx}]"
                dep_aliases: dict[str, JsonValue] = {}

                if layer_type in ("clipart-category", "clipart", "group-clipart-categories"):
                    mapped_type, opts, opt_status, dep_aliases = _resolve_clipart_options(
                        layer, cc_by_id, children_by_parent
                    )
                    has_opts = True
                elif layer_type == "text":
                    mapped_type = (
                        "textarea" if layer.get("form_input_type") == "textarea" else "text"
                    )
                    opts = []
                    opt_status = "not_observed"
                    has_opts = False
                elif layer_type == "photo":
                    mapped_type = "file"
                    opts = []
                    opt_status = "not_observed"
                    has_opts = False
                elif layer_type == "additional-option":
                    raw_opts = layer.get("options") or []
                    opts = [
                        PersonalizationOption(
                            value_raw=o.get("value", o) if isinstance(o, dict) else o,
                            label_raw=str(o.get("label", o)) if isinstance(o, dict) else str(o),
                            position=i,
                        )
                        for i, o in enumerate(raw_opts)
                    ]
                    mapped_type = "select" if opts else "checkbox"
                    opt_status = "complete" if opts else "not_observed"
                    has_opts = bool(opts)
                elif layer_type == "option":
                    # Options live in a separate Teeinblue "additional option" resource that the
                    # campaign JSON does not include: the field is known, its options are not.
                    mapped_type = "select"
                    opts = []
                    opt_status = "not_observed"
                    has_opts = False
                    unexplored_paths.append(
                        f"{json_path} (additional option {layer.get('additional_option')}: "
                        "values not in campaign JSON)"
                    )
                else:
                    mapped_type = "unknown"
                    opts = []
                    opt_status = "not_observed"
                    has_opts = False
                    unmapped_types.add(layer_type)
                    unexplored_paths.append(f"{json_path} (unmapped type: {layer_type})")

                acc = accumulators.get(dkey)
                if acc is None:
                    idx_match = _REPEAT_INDEX_RE.search(lbl)
                    repeat_idx = int(idx_match.group(1)) if idx_match else None
                    acc = _FieldAccumulator(
                        key=fkey,
                        label_raw=lbl,
                        field_type=mapped_type,
                        has_options=has_opts,
                        options_status=opt_status,
                        index=repeat_idx,
                        repeat_by=template_key
                        if (repeat_idx is not None and has_template_chooser)
                        else None,
                        parent_group=(
                            f"{group_noun} #{repeat_idx}"
                            if (repeat_idx is not None and has_template_chooser)
                            else None
                        ),
                    )
                    accumulators[dkey] = acc

                if layer.get("required") is True:
                    acc.required = True
                elif layer.get("required") is False and acc.required is None:
                    acc.required = False

                max_len = layer.get("max_length")
                if isinstance(max_len, int) and max_len > 0:
                    acc.max_length = max(acc.max_length or 0, max_len)

                placeholder = layer.get("form_placeholder")
                if placeholder and "placeholder" not in acc.constraints:
                    acc.constraints["placeholder"] = str(placeholder)

                if opt_status == "complete":
                    acc.options_status = "complete"
                acc.dep_aliases.update(dep_aliases)
                for opt in opts:
                    val_key = str(opt.value_raw)
                    if val_key not in acc.options_by_val:
                        acc.options_by_val[val_key] = PersonalizationOption(
                            value_raw=opt.value_raw,
                            label_raw=opt.label_raw,
                            position=len(acc.options_by_val),
                            thumbnail_ref=opt.thumbnail_ref,
                        )

                if t_name and t_name not in acc.templates_seen:
                    acc.templates_seen.append(t_name)
                acc.dependencies.append(layer.get("dependency"))
                acc.json_paths.append(json_path)

        acc_by_key = {acc.key: acc for acc in accumulators.values()}

        # An "option" layer's values live outside the campaign JSON, but the layers that
        # depend on it name each value: those give its option count (labels unknown).
        for ctrl_id, ctrl_key in layer_id_to_field_key.items():
            ctrl_acc = acc_by_key.get(ctrl_key)
            if ctrl_acc is None or ctrl_acc.options_by_val or ctrl_acc.field_type != "select":
                continue
            seen: dict[str, Any] = {}
            for dep_acc in accumulators.values():
                for dep in dep_acc.dependencies:
                    for item in (dep or {}).get("dependencies") or []:
                        if isinstance(item, dict) and str(item.get("element")) == ctrl_id:
                            seen.update({str(v): v for v in item.get("value") or []})
            for position, value in enumerate(seen[k] for k in sorted(seen)):
                ctrl_acc.options_by_val[str(value)] = PersonalizationOption(
                    value_raw=value, label_raw=f"Option {position + 1}", position=position
                )
            if seen:
                ctrl_acc.has_options = True
                ctrl_acc.inferred_options = True

        # Emit PersonalizationField + EvidenceItem for each accumulated field
        for acc in accumulators.values():
            visible_when: dict[str, JsonValue] = {}
            if has_template_chooser and 0 < len(acc.templates_seen) < len(named_templates):
                visible_when[template_key] = list(acc.templates_seen)

            if acc.dependencies and all(
                isinstance(d, dict) and d.get("dependencies") for d in acc.dependencies
            ):
                dep_values: dict[str, list[JsonValue]] = {}
                any_show_by_default = False
                for dep in acc.dependencies:
                    assert dep is not None
                    if dep.get("show_by_default"):
                        any_show_by_default = True
                    for item in dep.get("dependencies") or []:
                        if not isinstance(item, dict):
                            continue
                        ctrl_id = str(item.get("element") or "")
                        ctrl_key = layer_id_to_field_key.get(ctrl_id, ctrl_id)
                        if not ctrl_key:
                            continue
                        ctrl_acc = acc_by_key.get(ctrl_key)
                        vals = dep_values.setdefault(ctrl_key, [])
                        for raw_val in item.get("value") or []:
                            mapped_val: JsonValue = (
                                ctrl_acc.dep_aliases.get(str(raw_val), raw_val)
                                if ctrl_acc is not None
                                else raw_val
                            )
                            if mapped_val not in vals:
                                vals.append(mapped_val)

                varies_by: list[JsonValue] = []
                for ctrl_key, vals in dep_values.items():
                    ctrl_acc = acc_by_key.get(ctrl_key)
                    all_ctrl_vals = (
                        {str(v) for v in ctrl_acc.options_by_val.keys()}
                        if ctrl_acc is not None and ctrl_acc.options_by_val
                        else set()
                    )
                    if all_ctrl_vals and {str(v) for v in vals} >= all_ctrl_vals:
                        varies_by.append(ctrl_key)
                    else:
                        visible_when[ctrl_key] = vals

                if varies_by:
                    acc.constraints["varies_by"] = (
                        varies_by[0] if len(varies_by) == 1 else varies_by
                    )
                if not any_show_by_default:
                    acc.constraints["show_by_default"] = False

            field_path = f"personalization.fields[{_escape_field_key(acc.key)}]"
            ev = context.new_evidence(
                url=campaign_url,
                captured_at=captured_at,
                method=EvidenceMethod.JSON_LD,
                field_path=field_path,
                selector_or_json_path=f"teeinblue_campaign_json: {acc.json_paths[0]}",
                raw_excerpt=json.dumps(
                    {
                        "key": acc.key,
                        "label": acc.label_raw,
                        "type": acc.field_type,
                        "options_count": len(acc.options_by_val) if acc.has_options else None,
                    }
                )[:2000],
            )
            evidence.append(ev)

            field_options: list[PersonalizationOption | str | int] | None = (
                list(acc.options_by_val.values()) if acc.has_options else None
            )
            fields.append(
                PersonalizationField(
                    key=acc.key,
                    label_raw=acc.label_raw,
                    type=acc.field_type,
                    parent_group=acc.parent_group,
                    index=acc.index,
                    required=acc.required,
                    options=field_options,
                    options_status="partial"
                    if acc.inferred_options
                    else "complete"
                    if (acc.has_options and acc.options_by_val)
                    else "not_observed",
                    repeat_by=acc.repeat_by,
                    visible_when=visible_when or None,
                    constraints=acc.constraints,
                    max_length=acc.max_length,
                    observed_in_path=acc.json_paths[0],
                    evidence_ids=[ev.id],
                )
            )

    # Expand actual two-level groups after dependency aggregation, keeping simple
    # category groups and their stable keys unchanged.
    expanded: list[PersonalizationField] = []
    renamed: dict[str, str] = {}
    for field_item in fields:
        group_layer = next(
            (
                layer
                for aw in artworks
                for template in aw.get("data") or []
                for layer in template.get("layers") or []
                if isinstance(layer, dict)
                and layer.get("type") == "group-clipart-categories"
                and _canonical_field_key(layer, _layer_label(layer), cc_by_id) == field_item.key
            ),
            None,
        )
        group_id = group_layer.get("grouped_clipart") if group_layer else None
        children = children_by_parent.get(group_id, []) if isinstance(group_id, int) else []
        children = [child for child in children if child.get("options")]
        if not children:
            expanded.append(field_item)
            continue
        variants = list(dict.fromkeys(str(c.get("name") or "Option") for c in children))
        styles: list[PersonalizationOption] = []
        names: dict[str, int] = {}
        for child in children:
            variant = str(child.get("name") or "")
            for index, option in enumerate(child.get("options") or []):
                name = str(option.get("name") or f"Style {index + 1}")
                name = (
                    re.sub(
                        r"(?<![A-Za-z0-9])" + re.escape(variant) + r"(?![A-Za-z0-9])",
                        "",
                        name,
                        flags=re.IGNORECASE,
                    ).strip(" -_")
                    or f"Style {index + 1}"
                )
                canonical = _dedupe_key(name)
                if canonical in names:
                    continue
                # Unrelated child naming conventions still share positional styles.
                if child is not children[0] and index < len(styles):
                    names[canonical] = index
                    continue
                if len(styles) >= 60:
                    continue
                names[canonical] = len(styles)
                styles.append(
                    PersonalizationOption(
                        value_raw=name,
                        label_raw=name,
                        position=len(styles),
                        thumbnail_ref=_cdn_url(option.get("thumbnail")),
                    )
                )
        if len(variants) == 1:
            expanded.append(field_item.model_copy(update={"options": styles}))
            continue
        variant_key = field_item.key + "_variant"
        renamed[field_item.key] = variant_key
        variant_options = [
            PersonalizationOption(
                value_raw=name,
                label_raw=name,
                position=i,
                thumbnail_ref=_cdn_url(
                    next(c for c in children if str(c.get("name") or "Option") == name).get(
                        "thumbnail"
                    )
                ),
            )
            for i, name in enumerate(variants)
        ]
        expanded.append(
            field_item.model_copy(
                update={
                    "key": variant_key,
                    "label_raw": (field_item.label_raw or field_item.key) + " Variant",
                    "options": variant_options,
                }
            )
        )
        visibility = field_item.visible_when if isinstance(field_item.visible_when, dict) else {}
        expanded.append(
            field_item.model_copy(
                update={
                    "key": field_item.key + "_style",
                    "label_raw": (field_item.label_raw or field_item.key) + " Style",
                    "options": styles,
                    "visible_when": {**visibility, variant_key: variants},
                }
            )
        )
    fields = expanded
    for field_item in fields:
        if isinstance(field_item.visible_when, dict):
            field_item.visible_when = {
                renamed.get(key, key): condition_value
                for key, condition_value in field_item.visible_when.items()
            }
        field_dependencies = field_item.constraints.get("varies_by")
        if isinstance(field_dependencies, str):
            field_item.constraints["varies_by"] = renamed.get(
                field_dependencies, field_dependencies
            )
        elif isinstance(field_dependencies, list):
            field_item.constraints["varies_by"] = [
                renamed.get(key, key) if isinstance(key, str) else key for key in field_dependencies
            ]
    has_personalization = len(fields) > 0
    root_ev = context.new_evidence(
        url=campaign_url,
        captured_at=captured_at,
        method=EvidenceMethod.JSON_LD,
        field_path="personalization.has_personalization",
        selector_or_json_path="teeinblue_campaign_json: artworks",
        raw_excerpt=json.dumps(
            {
                "campaign_id": payload.get("id"),
                "field_count": len(fields),
                "has_live_preview": has_live_preview,
            }
        )[:2000],
    )
    evidence.append(root_ev)

    coverage = (
        Coverage.PARTIAL
        if unmapped_types or unexplored_paths
        else (Coverage.COMPLETE_FOR_OBSERVED_SCOPE if has_personalization else Coverage.FAILED)
    )

    return PersonalizationResult(
        has_personalization=has_personalization,
        has_live_preview=has_live_preview,
        coverage=coverage,
        fields=fields,
        observed_paths=observed_paths,
        unexplored_paths=unexplored_paths,
        evidence_ids=[root_ev.id],
        evidence=evidence,
        captured_at=captured_at,
    )
