"""Bounded Playwright DOM personalization extractor for Pawfect House."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from playwright.async_api import Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from app.crawlers.base.context import ExtractionContext
from app.crawlers.browser.runner import BrowserPageSession
from app.personalization import clean_schema
from app.schemas.enums import Coverage, EvidenceMethod
from app.schemas.extraction import (
    DeepCrawlBudget,
    EvidenceItem,
    PersonalizationField,
    PersonalizationOption,
    PersonalizationResult,
)
from app.storage import ObjectStore, content_key

FORM_ROOT_SELECTOR = "[data-personalization-form]"
LOADING_SELECTOR = "[data-personalization-loading], [data-personalization]"
ALLOWLISTED_BRANCH_CONTROLS = ("people_count", "member_type", "gender", "quote_mode")
_REPEAT_SUFFIX_RE = re.compile(r"\s*#(\d+)\b")


def escape_field_key(key: str) -> str:
    return key.replace("%", "%25").replace("[", "%5B").replace("]", "%5D")


def _slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return cleaned or "field"


def _normalize_label_and_index(label_raw: str | None) -> tuple[str | None, int | None]:
    if not label_raw:
        return None, None
    match = _REPEAT_SUFFIX_RE.search(label_raw)
    if match is None:
        return label_raw.strip(), None
    index = int(match.group(1))
    base = _REPEAT_SUFFIX_RE.sub("", label_raw).strip()
    return base, index


_DOM_EXTRACT_JS = """
(formSelector) => {
  const root = document.querySelector(formSelector);
  if (!root) return null;

  const isVisible = (el) => {
    if (!el) return false;
    if (el.closest('[hidden]')) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    return true;
  };

  const labelFor = (el) => {
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label').trim();
    if (el.id) {
      const lbl = root.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) return lbl.textContent.trim();
    }
    const parentLabel = el.closest('label');
    if (parentLabel) {
      const clone = parentLabel.cloneNode(true);
      clone.querySelectorAll('input, select, textarea, button').forEach((n) => n.remove());
      const txt = clone.textContent.trim();
      if (txt) return txt;
    }
    const fieldset = el.closest('fieldset');
    if (fieldset) {
      const legend = fieldset.querySelector('legend');
      if (legend) return legend.textContent.trim();
    }
    return null;
  };

  const groupLabelFor = (grp, firstEl) => {
    const anchor = grp || firstEl;
    if (anchor) {
      const fieldset = anchor.closest('fieldset');
      if (fieldset) {
        const legend = fieldset.querySelector('legend');
        if (legend && legend.textContent.trim()) return legend.textContent.trim();
      }
    }
    if (grp) {
      const labelledBy = grp.getAttribute('aria-labelledby');
      if (labelledBy) {
        const parts = labelledBy
          .split(/\\s+/)
          .map((id) => {
            const target = document.getElementById(id);
            return target ? target.textContent.trim() : '';
          })
          .filter(Boolean);
        if (parts.length) return parts.join(' ');
      }
      const ariaLabel = grp.getAttribute('aria-label');
      if (ariaLabel && ariaLabel.trim()) return ariaLabel.trim();
      const prev = grp.previousElementSibling;
      if (prev && /^(LABEL|H[1-6])$/.test(prev.tagName) && prev.textContent.trim()) {
        return prev.textContent.trim();
      }
      const direct = grp.querySelector(':scope > span, :scope > label');
      if (direct && direct.textContent.trim()) return direct.textContent.trim();
    }
    return null;
  };

  const groupFor = (el) => {
    const grp = el.closest('[data-field-group]');
    return grp ? grp.getAttribute('data-field-group') : null;
  };

  const indexFor = (el) => {
    const idxEl = el.closest('[data-person-index]');
    if (idxEl) {
      const n = Number(idxEl.getAttribute('data-person-index'));
      if (!Number.isNaN(n)) return n;
    }
    return null;
  };

  const controls = [];

  // 1. Native selects
  root.querySelectorAll('select').forEach((sel) => {
    if (!isVisible(sel)) return;
    const opts = [];
    let defaultVal = null;
    Array.from(sel.options).forEach((opt, idx) => {
      if (opt.value === '' && idx === 0 && sel.options.length > 1) return;
      if (opt.selected && opt.value !== '') defaultVal = opt.value;
      opts.push({
        value_raw: opt.value,
        label_raw: opt.textContent.trim(),
        position: opts.length + 1,
        selected: !!opt.selected,
      });
    });
    controls.push({
      key: sel.getAttribute('data-field-key') || sel.name || null,
      label_raw: labelFor(sel),
      type: 'select',
      parent_group: groupFor(sel),
      index: indexFor(sel),
      required: !!sel.required,
      options: opts,
      options_status: 'complete',
      default_value: defaultVal,
      max_length: null,
      constraints: {},
      selector: sel.name ? `select[name="${sel.name}"]` : 'select',
      is_branch: !!sel.closest('[data-branch-control]'),
      branch_control: sel.getAttribute('data-branch-control') || (sel.closest('[data-branch-control]') ? sel.closest('[data-branch-control]').getAttribute('data-branch-control') : null),
    });
  });

  // 2. Native radio groups by name
  const radioGroups = new Map();
  root.querySelectorAll('input[type="radio"]').forEach((radio) => {
    if (!isVisible(radio)) return;
    const name = radio.name || '__unnamed__';
    if (!radioGroups.has(name)) radioGroups.set(name, []);
    radioGroups.get(name).push(radio);
  });
  radioGroups.forEach((radios, name) => {
    const first = radios[0];
    const container = first.closest('[data-control-type]') || first.closest('fieldset') || first.parentElement;
    const ctrlType = (container && container.getAttribute('data-control-type')) || 'radio';
    const key = (container && container.getAttribute('data-field-key')) || name;
    let defaultVal = null;
    const opts = radios.map((r, idx) => {
      if (r.checked) defaultVal = r.value;
      const lbl = r.closest('label') ? r.closest('label').textContent.trim() : r.value;
      return {
        value_raw: r.value,
        label_raw: lbl || r.value,
        position: idx + 1,
        selected: !!r.checked,
      };
    });
    controls.push({
      key,
      label_raw: groupLabelFor(container, first),
      type: ctrlType,
      parent_group: groupFor(first),
      index: indexFor(first),
      required: radios.some((r) => r.required),
      options: opts,
      options_status: 'complete',
      default_value: defaultVal,
      max_length: null,
      constraints: {},
      selector: `input[type="radio"][name="${name}"]`,
      is_branch: !!(first.closest('[data-branch-control]')),
      branch_control: first.closest('[data-branch-control]') ? first.closest('[data-branch-control]').getAttribute('data-branch-control') : null,
    });
  });

  // 3. Custom [role="radiogroup"]
  root.querySelectorAll('[role="radiogroup"]').forEach((grp) => {
    if (!isVisible(grp)) return;
    const items = Array.from(grp.querySelectorAll('[role="radio"]')).filter(isVisible);
    if (!items.length) return;
    const key = grp.getAttribute('data-field-key') || grp.getAttribute('aria-label') || 'radiogroup';
    const ctrlType = grp.getAttribute('data-control-type') || 'radio';
    const label = groupLabelFor(grp, items[0]);
    let defaultVal = null;
    const opts = items.map((item, idx) => {
      const val = item.getAttribute('data-value') || item.textContent.trim();
      const sel = item.getAttribute('aria-checked') === 'true';
      if (sel) defaultVal = val;
      return {
        value_raw: val,
        label_raw: item.textContent.trim(),
        position: idx + 1,
        selected: sel,
      };
    });
    controls.push({
      key,
      label_raw: label,
      type: ctrlType,
      parent_group: groupFor(grp),
      index: indexFor(grp),
      required: grp.getAttribute('aria-required') === 'true' ? true : null,
      options: opts,
      options_status: 'complete',
      default_value: defaultVal,
      max_length: null,
      constraints: {},
      selector: `[role="radiogroup"][data-field-key="${key}"]`,
      is_branch: grp.hasAttribute('data-branch-control'),
      branch_control: grp.getAttribute('data-branch-control'),
    });
  });

  // 4. Text / textarea inputs
  root.querySelectorAll('input[type="text"], textarea').forEach((inp) => {
    if (!isVisible(inp)) return;
    const maxLen = inp.maxLength > 0 ? inp.maxLength : null;
    controls.push({
      key: inp.getAttribute('data-field-key') || inp.name || null,
      label_raw: labelFor(inp),
      type: inp.tagName.toLowerCase() === 'textarea' ? 'textarea' : 'text',
      parent_group: groupFor(inp),
      index: indexFor(inp),
      required: !!inp.required,
      options: null,
      options_status: 'not_observed',
      default_value: inp.value || null,
      max_length: maxLen,
      constraints: {},
      selector: inp.name ? `input[name="${inp.name}"]` : 'input[type="text"]',
      is_branch: false,
      branch_control: null,
    });
  });

  // 5. File inputs (recorded, never used)
  root.querySelectorAll('input[type="file"]').forEach((inp) => {
    if (!isVisible(inp)) return;
    const constraints = {};
    if (inp.accept) constraints.accept = inp.accept;
    controls.push({
      key: inp.getAttribute('data-field-key') || inp.name || null,
      label_raw: labelFor(inp),
      type: 'file',
      parent_group: groupFor(inp),
      index: indexFor(inp),
      required: !!inp.required,
      options: null,
      options_status: 'not_observed',
      default_value: null,
      max_length: null,
      constraints,
      selector: inp.name ? `input[name="${inp.name}"]` : 'input[type="file"]',
      is_branch: false,
      branch_control: null,
    });
  });

  return {
    has_live_preview: root.getAttribute('data-live-preview') === 'true' ? true : null,
    controls,
    form_excerpt: root.outerHTML.slice(0, 500),
  };
}
"""


@dataclass
class _ObservedControl:
    key: str
    label_raw: str | None
    type: str
    parent_group: str | None
    index: int | None
    required: bool | None
    options: list[dict[str, Any]] | None
    options_status: str
    default_value: Any
    max_length: int | None
    constraints: dict[str, Any]
    selector: str
    is_branch: bool
    branch_control: str | None


async def _snapshot_dom(
    page: Page, form_selector: str
) -> tuple[bool | None, list[_ObservedControl], str]:
    raw = await page.evaluate(_DOM_EXTRACT_JS, form_selector)
    if raw is None:
        return None, [], ""
    controls: list[_ObservedControl] = []
    for item in raw["controls"]:
        key = item["key"] or _slugify(item["label_raw"] or "field")
        controls.append(
            _ObservedControl(
                key=key,
                label_raw=item["label_raw"],
                type=item["type"],
                parent_group=item["parent_group"],
                index=item["index"],
                required=item["required"],
                options=item["options"],
                options_status=item["options_status"],
                default_value=item["default_value"],
                max_length=item["max_length"],
                constraints=item["constraints"],
                selector=item["selector"],
                is_branch=bool(item["is_branch"]),
                branch_control=item["branch_control"],
            )
        )
    return raw["has_live_preview"], controls, raw["form_excerpt"]


def _collapse_repeats(
    controls: list[_ObservedControl],
) -> tuple[list[_ObservedControl], str | None]:
    """Detect repeated #N fields and collapse #2..#N into the #1 template with repeat_by."""
    count_key = next(
        (c.key for c in controls if c.key in {"people_count", "member_count"}),
        None,
    )
    by_key: dict[str, list[_ObservedControl]] = {}
    for ctrl in controls:
        by_key.setdefault(ctrl.key, []).append(ctrl)

    collapsed: list[_ObservedControl] = []
    for key, group in by_key.items():
        if len(group) == 1:
            collapsed.append(group[0])
            continue
        # Keep #1 (lowest index) as the canonical repeated field definition.
        group_sorted = sorted(group, key=lambda c: c.index or 0)
        first = group_sorted[0]
        constraints = dict(first.constraints)
        constraints["observed_repeat_count"] = len(group_sorted)
        collapsed.append(
            _ObservedControl(
                key=key,
                label_raw=first.label_raw,
                type=first.type,
                parent_group=first.parent_group,
                index=first.index or 1,
                required=first.required,
                options=first.options,
                options_status=first.options_status,
                default_value=first.default_value,
                max_length=first.max_length,
                constraints=constraints,
                selector=first.selector,
                is_branch=first.is_branch,
                branch_control=first.branch_control,
            )
        )
    return collapsed, count_key


def _signature(controls: list[_ObservedControl]) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    """Field-signature fingerprint ignoring repeat count and hair/skin combinations."""
    sigs: list[tuple[str, str, tuple[str, ...]]] = []
    for ctrl in controls:
        opt_vals = (
            tuple(str(o["value_raw"]) for o in ctrl.options) if ctrl.options is not None else ()
        )
        sigs.append((ctrl.key, ctrl.type, opt_vals))
    return tuple(sorted(set(sigs)))


async def _apply_interaction(page: Page, ctrl: _ObservedControl, value: str) -> None:
    if ctrl.type == "select":
        await page.locator(ctrl.selector).first.select_option(value)
    elif ctrl.type in {"radio", "image_radio"} and ctrl.selector.startswith("input"):
        await page.locator(f'{ctrl.selector}[value="{value}"]').first.check()
    else:
        # Custom [role="radio"] inside [role="radiogroup"]
        await page.locator(f'{ctrl.selector} [role="radio"][data-value="{value}"]').first.click()


def _branch_options(ctrl: _ObservedControl) -> list[str]:
    if not ctrl.options:
        return []
    values = [str(opt["value_raw"]) for opt in ctrl.options]
    if ctrl.key == "people_count" and len(values) > 2:
        # Only explore min and max for people_count to avoid combinatorial blowup.
        return [values[0], values[-1]]
    return values


async def extract_dynamic_personalization(
    session: BrowserPageSession,
    context: ExtractionContext,
    budget: DeepCrawlBudget,
    *,
    form_selector: str = FORM_ROOT_SELECTOR,
    sentinel_timeout_ms: float = 5_000,
    store: ObjectStore | None = None,
    capture_screenshot: bool = False,
) -> PersonalizationResult:
    """Wait for form sentinel, extract fields, and traverse allowlisted branches within budget."""
    start = time.monotonic()
    page = session.page
    effective_timeout = min(sentinel_timeout_ms, max(100.0, budget.timeout_seconds * 1000.0))

    try:
        await page.locator(form_selector).wait_for(state="visible", timeout=effective_timeout)
    except PlaywrightTimeoutError:
        loading_visible = await page.locator(LOADING_SELECTOR).count() > 0
        reason = "form_root_timeout" if loading_visible else "form_root_missing"
        ev = context.new_evidence(
            url=session.url,
            captured_at=session.captured_at,
            method=EvidenceMethod.RENDERED_DOM,
            field_path="personalization.coverage",
            selector_or_json_path=form_selector,
            raw_excerpt=f"Sentinel {form_selector} did not appear ({reason})",
        )
        return PersonalizationResult(
            has_personalization=None,
            coverage=Coverage.FAILED,
            unexplored_paths=[reason],
            evidence_ids=[ev.id],
            evidence=[ev],
            captured_at=session.captured_at,
        )

    has_live_preview, initial_controls, form_excerpt = await _snapshot_dom(page, form_selector)
    initial_collapsed, repeat_key = _collapse_repeats(initial_controls)

    root_ev = context.new_evidence(
        url=session.url,
        captured_at=session.captured_at,
        method=EvidenceMethod.RENDERED_DOM,
        field_path="personalization.has_personalization",
        selector_or_json_path=form_selector,
        raw_excerpt=form_excerpt,
    )

    discovered_fields: dict[str, _ObservedControl] = {c.key: c for c in initial_collapsed}
    initial_keys = set(discovered_fields.keys())
    observed_in_path_map: dict[str, str] = {k: "initial" for k in initial_keys}
    observed_paths: list[str] = ["initial"]
    unexplored_paths: list[str] = []

    sibling_snapshots: dict[tuple[tuple[tuple[str, str], ...], str], dict[str, set[str]]] = {}
    control_option_order: dict[str, list[str]] = {}
    for ctrl in initial_collapsed:
        b_key = ctrl.branch_control or ctrl.key
        if b_key in ALLOWLISTED_BRANCH_CONTROLS and ctrl.options:
            control_option_order.setdefault(
                ctrl.key, [str(opt["value_raw"]) for opt in ctrl.options]
            )
            if ctrl.default_value is not None:
                sibling_snapshots.setdefault(((), ctrl.key), {})[str(ctrl.default_value)] = set(
                    initial_keys
                )

    seen_signatures: set[tuple[tuple[str, str, tuple[str, ...]], ...]] = {
        _signature(initial_collapsed)
    }

    interactions_used = 0
    branches_explored = 0
    budget_hit = False

    # Queue of branch paths to explore: list of (control_key, value)
    pending_paths: list[list[tuple[str, str]]] = []
    for ctrl in initial_collapsed:
        b_key = ctrl.branch_control or ctrl.key
        if b_key in ALLOWLISTED_BRANCH_CONTROLS and ctrl.options:
            for val in _branch_options(ctrl):
                if ctrl.default_value is not None and str(ctrl.default_value) == val:
                    observed_paths.append(f"{ctrl.key}={val}")
                    continue
                pending_paths.append([(ctrl.key, val)])

    explored_path_keys: set[tuple[tuple[str, str], ...]] = set()

    while pending_paths:
        path = pending_paths.pop(0)
        path_tuple = tuple(path)
        if path_tuple in explored_path_keys:
            continue
        explored_path_keys.add(path_tuple)
        path_str = " > ".join(f"{k}={v}" for k, v in path)

        if len(path) > budget.max_depth:
            budget_hit = True
            unexplored_paths.append(path_str)
            continue
        if branches_explored >= budget.max_branches:
            budget_hit = True
            unexplored_paths.append(path_str)
            continue
        if (time.monotonic() - start) >= budget.timeout_seconds:
            budget_hit = True
            unexplored_paths.append(path_str)
            continue
        if interactions_used + len(path) > budget.max_interactions:
            budget_hit = True
            unexplored_paths.append(path_str)
            continue

        # Fresh page per branch to guarantee clean state.
        branch_page = await session.fresh_page(timeout_ms=effective_timeout)
        await branch_page.locator(form_selector).wait_for(
            state="visible", timeout=effective_timeout
        )

        applied_ok = True
        for ctrl_key, val in path:
            _, step_controls, _ = await _snapshot_dom(branch_page, form_selector)
            step_collapsed, _ = _collapse_repeats(step_controls)
            target = next((c for c in step_collapsed if c.key == ctrl_key), None)
            if target is None:
                applied_ok = False
                break
            interactions_used += 1
            await _apply_interaction(branch_page, target, val)

        if not applied_ok:
            unexplored_paths.append(path_str)
            continue

        branches_explored += 1
        observed_paths.append(path_str)

        _, branch_controls, _ = await _snapshot_dom(branch_page, form_selector)
        branch_collapsed, branch_repeat_key = _collapse_repeats(branch_controls)
        if branch_repeat_key and not repeat_key:
            repeat_key = branch_repeat_key

        sig = _signature(branch_collapsed)
        is_new_sig = sig not in seen_signatures
        seen_signatures.add(sig)

        branch_key_set = {c.key for c in branch_collapsed}
        parent_prefix = tuple(path[:-1])
        branch_ctrl_key, branch_val = path[-1]
        sibling_snapshots.setdefault((parent_prefix, branch_ctrl_key), {})[branch_val] = (
            branch_key_set
        )

        for ctrl in branch_collapsed:
            if ctrl.key not in discovered_fields:
                discovered_fields[ctrl.key] = ctrl
                observed_in_path_map[ctrl.key] = path_str

            # Enqueue newly revealed allowlisted branch controls only.
            b_key = ctrl.branch_control or ctrl.key
            if (
                is_new_sig
                and ctrl.key not in initial_keys
                and b_key in ALLOWLISTED_BRANCH_CONTROLS
                and ctrl.options
                and all(step_k != ctrl.key for step_k, _ in path)
            ):
                control_option_order.setdefault(
                    ctrl.key, [str(opt["value_raw"]) for opt in ctrl.options]
                )
                if ctrl.default_value is not None:
                    sibling_snapshots.setdefault((tuple(path), ctrl.key), {})[
                        str(ctrl.default_value)
                    ] = branch_key_set
                for val in _branch_options(ctrl):
                    if ctrl.default_value is not None and str(ctrl.default_value) == val:
                        continue
                    next_path = [*path, (ctrl.key, val)]
                    if tuple(next_path) not in explored_path_keys:
                        pending_paths.append(next_path)

    # Derive visible_when by comparing field sets across explored sibling branches of each control.
    visible_when_map: dict[str, dict[str, list[str]]] = {}
    for (p_prefix, ctrl_key), by_val in sibling_snapshots.items():
        if len(by_val) < 2:
            continue
        ordered_vals = [v for v in control_option_order.get(ctrl_key, []) if v in by_val] or list(
            by_val.keys()
        )
        union_keys = set().union(*by_val.values())
        for fkey in union_keys:
            present_in = [v for v in ordered_vals if fkey in by_val[v]]
            if 0 < len(present_in) < len(ordered_vals):
                conds = visible_when_map.setdefault(fkey, {})
                for pk, pv in p_prefix:
                    if pk not in conds:
                        conds[pk] = [pv]
                conds[ctrl_key] = present_in

    evidence_items: list[EvidenceItem] = [root_ev]
    schema_evidence_ids: list[UUID] = [root_ev.id]

    if capture_screenshot:
        png = await session.capture_screenshot(requested=True)
        if png is not None and store is not None:
            storage_key = content_key(png)
            store.put(storage_key, png)
            shot_ev = context.new_evidence(
                url=session.url,
                captured_at=session.captured_at,
                method=EvidenceMethod.RENDERED_DOM,
                field_path="personalization.screenshot",
                selector_or_json_path=form_selector,
                raw_excerpt=f"screenshot:{storage_key}",
            )
            evidence_items.append(shot_ev)
            schema_evidence_ids.append(shot_ev.id)

    fields: list[PersonalizationField] = []
    for ctrl in discovered_fields.values():
        field_path = f"personalization.fields[{escape_field_key(ctrl.key)}]"
        field_ev = context.new_evidence(
            url=session.url,
            captured_at=session.captured_at,
            method=EvidenceMethod.RENDERED_DOM,
            field_path=field_path,
            selector_or_json_path=ctrl.selector,
            raw_excerpt=ctrl.label_raw or ctrl.key,
        )
        evidence_items.append(field_ev)

        _, detected_idx = _normalize_label_and_index(ctrl.label_raw)
        is_repeated = detected_idx is not None or ctrl.parent_group in {"person", "member"}
        ctrl_repeat_by = (
            repeat_key if (is_repeated and repeat_key and ctrl.key != repeat_key) else None
        )

        opts: list[PersonalizationOption | str | int] | None = None
        if ctrl.options is not None:
            opts = [
                PersonalizationOption(
                    value_raw=opt["value_raw"],
                    label_raw=opt["label_raw"],
                    position=opt["position"],
                    selected=opt["selected"],
                    evidence_id=field_ev.id,
                )
                for opt in ctrl.options
            ]

        fields.append(
            PersonalizationField(
                key=ctrl.key,
                label_raw=ctrl.label_raw,
                type=ctrl.type,
                parent_group=ctrl.parent_group,
                index=ctrl.index or detected_idx,
                required=ctrl.required,
                options=opts,
                options_status="complete" if opts is not None else "not_observed",
                default_value=ctrl.default_value,
                repeat_by=ctrl_repeat_by,
                visible_when=visible_when_map.get(ctrl.key),
                constraints=ctrl.constraints,
                max_length=ctrl.max_length,
                observed_in_path=observed_in_path_map.get(ctrl.key, "initial"),
                evidence_ids=[field_ev.id],
            )
        )

    coverage = Coverage.PARTIAL if budget_hit else Coverage.COMPLETE_FOR_OBSERVED_SCOPE

    result = PersonalizationResult(
        has_personalization=True,
        has_live_preview=has_live_preview,
        coverage=coverage,
        fields=fields,
        observed_paths=observed_paths,
        unexplored_paths=unexplored_paths,
        evidence_ids=schema_evidence_ids,
        evidence=evidence_items,
        captured_at=session.captured_at,
    )

    return PersonalizationResult.model_validate(
        clean_schema(result).model_dump()
        | {"evidence": result.evidence, "captured_at": result.captured_at}
    )
