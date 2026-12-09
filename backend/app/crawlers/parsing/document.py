"""Selector registry and evidence collector shared by the source's pure parsers."""

from pathlib import Path
from typing import Literal
from uuid import UUID

import yaml
from pydantic import BaseModel, ConfigDict
from selectolax.parser import HTMLParser, Node

from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fetcher import FetchResult
from app.schemas.enums import EvidenceMethod
from app.schemas.extraction import EvidenceItem, FieldDiagnostic


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selector: str
    mode: Literal["text", "attr", "json", "html"]
    attr: str | None
    scope: str
    fallback: list[str]
    cardinality: Literal["one", "many", "zero_or_one"]
    verified: bool = False


class Registry(BaseModel):
    source: str
    version: str
    verified: Literal[False]
    rules: dict[str, Rule]


def load_registry(path: Path) -> Registry:
    return Registry.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


class Document:
    def __init__(self, result: FetchResult, context: ExtractionContext, registry: Registry) -> None:
        self.result = result
        self.context = context
        self.registry = registry
        self.tree = HTMLParser(result.content)
        self.evidence: list[EvidenceItem] = []
        self.diagnostics: list[FieldDiagnostic] = []

    def nodes(self, key: str, root: Node | None = None) -> list[Node]:
        rule = self.registry.rules[key]
        scope: HTMLParser | Node = root if root is not None else self.tree
        if root is None and rule.scope != "document":
            selected = self.tree.css_first(rule.scope)
            if selected is None:
                return []
            scope = selected
        for selector in [rule.selector, *rule.fallback]:
            nodes = scope.css(selector)
            if nodes:
                return nodes if rule.cardinality == "many" else nodes[:1]
        return []

    def value(self, key: str, root: Node | None = None) -> str | None:
        nodes = self.nodes(key, root)
        if not nodes:
            return None
        rule = self.registry.rules[key]
        node = nodes[0]
        if rule.mode == "attr":
            return node.attributes.get(rule.attr or "") or None
        if rule.mode == "html":
            return node.html or None
        return node.text(separator=" ", strip=True) or None

    def note(self, field: str, code: str, message: str, locator: str | None = None) -> None:
        self.diagnostics.append(
            FieldDiagnostic(field=field, code=code, message=message, selector_or_json_path=locator)
        )

    def add_evidence(
        self, field: str, raw: object, locator: str, method: EvidenceMethod = EvidenceMethod.HTML
    ) -> UUID:
        item = self.context.new_evidence(
            url=self.result.final_url,
            captured_at=self.result.fetched_at,
            method=method,
            field_path=field,
            selector_or_json_path=locator,
            raw_excerpt=str(raw)[:2000],
        )
        self.evidence.append(item)
        return item.id

    def html_evidence(self, field: str, raw: object, key: str) -> UUID:
        rule = self.registry.rules[key]
        return self.add_evidence(field, raw, f"{rule.scope} {rule.selector}")
