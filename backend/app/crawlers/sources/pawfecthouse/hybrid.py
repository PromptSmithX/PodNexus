"""Bounded DOM label resolution; campaign JSON remains the source of full swatches."""

import re
import time
from typing import Any

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from app.crawlers.base.context import ExtractionContext
from app.crawlers.browser.runner import BrowserPageSession
from app.personalization import clean_schema
from app.schemas.enums import Coverage, EvidenceMethod
from app.schemas.extraction import DeepCrawlBudget, PersonalizationOption, PersonalizationResult

SNAPSHOT = r"""() => Array.from(document.querySelectorAll('.tee-field, [data-field-key]')).filter(el =>
  el.getClientRects().length && !el.closest('[hidden]')
).map(el => {
  const labelEl = el.querySelector('.tee-field__heading, .tee-field__title, .tee-field__label, .tee-field-label, .tee-label, legend, label:not(.tee-clipart-label):not(.tee-radio-label)');
  const select = el.querySelector('select');
  let options = [];
  if (select) {
    options = Array.from(select.options).filter(o => o.value).map(o => ({
      value: o.value, label: o.textContent.trim(), selected: o.selected
    }));
  } else {
    const inputs = Array.from(el.querySelectorAll('input[type="radio"], input[type="checkbox"]'));
    if (inputs.length) {
      options = inputs.map(input => {
        const row = input.closest('.tee-clipart, .tee-radio, [role="radio"]') || input.parentElement;
        const lbl = (input.id && el.querySelector(`label[for="${CSS.escape(input.id)}"]`))
          || row?.querySelector('.tee-clipart-label, .tee-radio-label, label')
          || row;
        const img = lbl?.querySelector('img');
        const txt = (lbl?.dataset?.title || lbl?.textContent || img?.alt || input.value || '').trim();
        return {
          value: input.value || lbl?.dataset?.value || '',
          label: txt,
          selected: !!input.checked,
        };
      }).filter(o => o.label);
    } else {
      options = Array.from(el.querySelectorAll('.tee-radio, [role="radio"], .tee-clipart-label')).map(o => {
        const txt = (o.dataset?.title || o.querySelector('.tee-radio-label')?.textContent || o.textContent || '').trim();
        return {
          value: o.dataset?.value || '',
          label: txt,
          selected: o.classList.contains('active') || o.getAttribute('aria-checked') === 'true',
        };
      }).filter(o => o.label);
    }
  }
  return {
    id: el.id,
    key: el.dataset.fieldKey,
    label: (labelEl?.textContent || '').replace(/\s*\*\s*$/, '').trim(),
    options,
    select: !!select,
    is_template: el.classList.contains('tee-field--template') || /template$/i.test(el.id || ''),
  };
})"""


def layer_ids(constraints: dict[str, Any]) -> list[str]:
    value = constraints.get("layer_ids", [])
    return [str(v) for v in value] if isinstance(value, list) else []


async def _click_option(control: Any, value: str, select: bool, index: int) -> None:
    if select:
        await control.locator("select").select_option(value, timeout=2000)
        return
    if value:
        by_input = control.locator(f'input[value="{value}"]')
        if await by_input.count():
            input_id = await by_input.first.get_attribute("id")
            if input_id:
                lbl = control.locator(f'label[for="{input_id}"]:visible')
                if await lbl.count():
                    await lbl.first.click(timeout=2000)
                    return
    labels = control.locator(
        '.tee-clipart-label:visible, .tee-radio-label:visible, .tee-radio:visible, [role="radio"]:visible'
    )
    if await labels.count() > index:
        await labels.nth(index).click(timeout=2000)
        return
    await (
        control.locator('input[type="radio"], input[type="checkbox"]')
        .nth(index)
        .click(timeout=2000, force=True)
    )


async def _ensure_template_selected(page: Any, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for row in rows:
        if not row.get("is_template") or not row.get("options"):
            continue
        if any(opt.get("selected") for opt in row["options"]):
            continue
        control = (
            page.locator(f'[id="{row["id"]}"]')
            if row.get("id")
            else page.locator(".tee-field--template").first
        )
        first_val = str(row["options"][0].get("value") or "")
        await _click_option(control, first_val, bool(row.get("select")), 0)
        await page.wait_for_timeout(400)
        return list(await page.evaluate(SNAPSHOT))
    return rows


async def resolve_labels(
    session: BrowserPageSession,
    result: PersonalizationResult,
    budget: DeepCrawlBudget,
    context: ExtractionContext,
) -> PersonalizationResult:
    page = session.page
    deadline = time.monotonic() + budget.timeout_seconds
    interactions = 0
    visited: set[tuple[str, str]] = set()
    queue: list[list[tuple[str, str, bool, int]]] = [[]]
    branches = 0
    try:
        await page.locator(".tee-field:visible, [data-field-key]:visible").first.wait_for(
            state="visible", timeout=min(15_000, budget.timeout_seconds * 1000)
        )
        while queue and branches < max(1, budget.max_branches) and time.monotonic() < deadline:
            path = queue.pop(0)
            if len(path) > budget.max_depth:
                continue
            if path:
                first_control = page.locator(f'[id="{path[0][0]}"]')
                if not await first_control.is_visible():
                    await page.reload(
                        wait_until="domcontentloaded",
                        timeout=max(1, (deadline - time.monotonic()) * 1000),
                    )
                    await page.locator(
                        ".tee-field:visible, [data-field-key]:visible"
                    ).first.wait_for(
                        state="visible",
                        timeout=min(10_000, max(1, (deadline - time.monotonic()) * 1000)),
                    )
                    initial_rows: list[dict[str, Any]] = await page.evaluate(SNAPSHOT)
                    await _ensure_template_selected(page, initial_rows)
            for identity, value, select, index in path:
                if interactions >= budget.max_interactions or time.monotonic() >= deadline:
                    break
                control = page.locator(f'[id="{identity}"]')
                await _click_option(control, value, select, index)
                interactions += 1
                await page.wait_for_timeout(150)
            rows: list[dict[str, Any]] = await page.evaluate(SNAPSHOT)
            if not path:
                rows = await _ensure_template_selected(page, rows)
            if await page.locator(
                '.tee-field input[type="file"], [data-personalization-form] input[type="file"]'
            ).count():
                result.has_photo_upload = True
            for row in rows:
                label = re.sub(r"\s*#1\b", "", row.get("label") or "").strip(" *:")
                if re.search(r"#(?:[2-9]|10)\b", row.get("label") or ""):
                    continue
                field = next(
                    (
                        f
                        for f in result.fields
                        if f.key == row.get("key")
                        or any(
                            (row.get("id") or "").endswith((str(layer), f"layer-{layer}"))
                            for layer in layer_ids(f.constraints)
                            if layer
                        )
                        or re.sub(r"\s*#1\b", "", (f.label_raw or "")).strip(" *:").casefold()
                        == label.casefold()
                    ),
                    None,
                )
                if field is None or not row.get("options"):
                    continue
                if label:
                    field.label_raw = label
                old = [o for o in field.options or [] if isinstance(o, PersonalizationOption)]
                for index, opt in enumerate(row["options"]):
                    value = str(opt.get("value") or "")
                    existing = next((o for o in old if str(o.value_raw) == value), None)
                    if existing is None and index < len(old):
                        existing = old[index]
                    if existing is None:
                        existing = PersonalizationOption(
                            value_raw=value or str(index), position=index
                        )
                        old.append(existing)
                    existing.label_raw = opt["label"]
                    existing.is_default = bool(opt.get("selected"))
                    existing.option_key = str(existing.value_raw)
                    branch = opt["label"].strip().upper()
                    key = (field.key, str(existing.value_raw))
                    if (
                        re.fullmatch(
                            r"(?:HUMAN|PETS?|MAN|WOMAN|KID BOY|KID GIRL|BABY BOY|BABY GIRL|BOY|GIRL|COUPLE|DOG|CAT|YOUNG MAN|AGED MAN|YOUNG WOMAN|AGED WOMAN)",
                            branch,
                        )
                        and key not in visited
                        and len(path) < budget.max_depth
                        and len(queue) + branches < budget.max_branches
                    ):
                        visited.add(key)
                        queue.append([*path, (row["id"], value, row["select"], index)])
                field.options = list(old)
                field.options_status = "complete"
                missing = f"{field.key}: option labels require rendered DOM"
                result.unexplored_paths = [
                    p
                    for p in result.unexplored_paths
                    if p != missing
                    and not (
                        field.observed_in_path
                        and p.startswith(f"{field.observed_in_path} (additional option")
                    )
                ]
                evidence = context.new_evidence(
                    url=session.url,
                    captured_at=session.captured_at,
                    method=EvidenceMethod.RENDERED_DOM,
                    field_path=f"personalization.fields[{field.key}]",
                    selector_or_json_path=f"#{row['id']}",
                    raw_excerpt=str(row["options"])[:2000],
                )
                result.evidence.append(evidence)
                field.evidence_ids.append(evidence.id)
            branches += 1
        if queue:
            result.unexplored_paths.append(
                "DOM branch exploration stopped at its depth/interaction/branch budget"
            )
    except (TimeoutError, PlaywrightTimeoutError):
        result.unexplored_paths.append(
            "DOM label resolution stopped at its time/interaction budget"
        )
    if not result.unexplored_paths:
        result.coverage = Coverage.COMPLETE_FOR_OBSERVED_SCOPE
    return PersonalizationResult.model_validate(
        clean_schema(result).model_dump()
        | {
            "evidence": result.evidence,
            "captured_at": result.captured_at,
            "product_tags": result.product_tags,
        }
    )
