"""Canonical personalization contract shared by extraction and persistence."""

import re

from app.schemas.extraction import PersonalizationOption, PersonalizationSchema

SLOT = re.compile(r"\s*#(\d+)\b")
DIVIDER = re.compile(r"^[-_=*\s.]*$")


def clean_schema(schema: PersonalizationSchema) -> PersonalizationSchema:
    schema = schema.model_copy(deep=True)
    count = next(
        (
            f
            for f in schema.fields
            if "number of" in (f.label_raw or "").lower()
            or f.type == "repeater_count"
            or f.key in {"people_count", "member_count"}
        ),
        None,
    )
    counts: list[int] = []
    if count:
        for option in count.options or []:
            raw = option.value_raw if isinstance(option, PersonalizationOption) else option
            if isinstance(option, PersonalizationOption) and str(option.label_raw).isdigit():
                raw = option.label_raw
            if str(raw).isdigit() and 0 < int(str(raw)) <= 100:
                counts.append(int(str(raw)))
        if counts:
            count.type = "repeater_count"
    mapping: dict[str, str] = {}
    slots = [int(m.group(1)) for f in schema.fields if (m := SLOT.search(f.label_raw or ""))]
    for f in schema.fields:
        match = SLOT.search(f.label_raw or "")
        if match:
            mapping[f.key] = re.sub(r"_" + match.group(1) + r"(?=_|$)", "", f.key, count=1)
    fields = []
    seen: set[str] = set()
    for f in schema.fields:
        if DIVIDER.fullmatch(f.label_raw or ""):
            continue
        match = SLOT.search(f.label_raw or "")
        slot = int(match.group(1)) if match else f.index
        if slot and slot > 1:
            continue
        f.key = mapping.get(f.key, f.key)
        if f.key in seen:
            continue
        seen.add(f.key)
        if slot:
            f.label_raw = SLOT.sub("", f.label_raw or "").strip()
            f.parent_group = SLOT.sub("", f.parent_group or "").strip() or None
            f.index = None
            f.is_repeatable = True
            f.repeat_min = min(counts) if counts else 1
            f.repeat_max = max(counts) if counts else max(slots, default=slot)
            f.repeat_by_key = count.key if count else f.repeat_by
            f.repeat_by = f.repeat_by_key
        f.repeat_by_key = f.repeat_by_key or f.repeat_by
        f.placeholder = f.placeholder or str(f.constraints.get("placeholder") or "") or None
        f.parent_field_key = mapping.get(f.parent_field_key or "", f.parent_field_key)
        if isinstance(f.visible_when, dict):
            f.visible_when = {
                mapping.get(k, k): v
                for k, v in f.visible_when.items()
                if not count or k != count.key
            }
            f.visible_when = f.visible_when or None
        for option in f.options or []:
            if isinstance(option, PersonalizationOption):
                option.option_key = option.option_key or str(option.value_raw)
                remote = option.image_url or option.thumbnail_ref
                option.image_url = (
                    remote if remote and remote.startswith(("https://", "http://")) else None
                )
                option.is_default = option.is_default or option.selected is True
        fields.append(f)
    schema.fields = fields
    keys = {f.key: f for f in fields}
    for f in fields:
        if not f.parent_field_key and isinstance(f.visible_when, dict):
            candidates = [
                (k, v)
                for k, v in f.visible_when.items()
                if k in keys and k != f.key and isinstance(v, list) and len(v) == 1
            ]
            if candidates:
                f.parent_field_key, values = candidates[-1]
                f.parent_option_key = str(values[0])
    photo = schema.has_photo_upload or any(
        f.type in {"file", "photo", "photo_upload"}
        or re.search(r"(?:upload|select)\s+(?:your\s+)?photo", f.label_raw or "", re.I)
        for f in fields
    )
    text = any(f.type in {"text", "textarea"} for f in fields)
    choices = any(f.type not in {"text", "textarea", "file", "unknown"} for f in fields)
    schema.has_photo_upload = photo
    schema.is_prompt_eligible = not photo
    schema.personalization_kind = (
        "photo_upload"
        if photo
        else "choices_and_text"
        if text and choices
        else "text_only"
        if text
        else "choices_only"
        if choices
        else "none"
    )
    return schema
