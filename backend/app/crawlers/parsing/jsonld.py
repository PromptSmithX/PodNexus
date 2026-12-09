import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import cast

from pydantic import JsonValue

from app.crawlers.parsing.urls import normalize_url, same_product


@dataclass(frozen=True)
class JsonProduct:
    data: dict[str, JsonValue]
    path: str


def objects(value: JsonValue, path: str) -> Iterator[JsonProduct]:
    if isinstance(value, list):
        for index, item in enumerate(value):
            yield from objects(item, f"{path}[{index}]")
    elif isinstance(value, dict):
        kind = value.get("@type")
        if kind == "Product" or isinstance(kind, list) and "Product" in kind:
            yield JsonProduct(value, path)
        graph = value.get("@graph")
        if graph is not None:
            yield from objects(graph, f"{path}.@graph")


def select_product(
    blocks: list[str], identities: list[str]
) -> tuple[JsonProduct | None, list[str]]:
    candidates: list[JsonProduct] = []
    warnings: list[str] = []
    for index, block in enumerate(blocks):
        try:
            # Preserve decimal literals exactly before the money/rating parser sees them.
            value = cast(JsonValue, json.loads(block, parse_float=str))
        except (ValueError, TypeError):
            warnings.append(f"invalid_json_ld: block {index}")
            continue
        candidates.extend(objects(value, f"json_ld[{index}]"))
    matches: list[tuple[int, JsonProduct]] = []
    for candidate in candidates:
        urls = [candidate.data.get("url"), candidate.data.get("@id")]
        entity = candidate.data.get("mainEntityOfPage")
        urls.append(entity.get("@id") if isinstance(entity, dict) else entity)
        offers = candidate.data.get("offers")
        if isinstance(offers, dict):
            urls.append(offers.get("url"))
        elif isinstance(offers, list):
            urls.extend(offer.get("url") for offer in offers if isinstance(offer, dict))
        score = 0
        for raw in urls:
            if isinstance(raw, str):
                resolved = normalize_url(raw, identities[0])
                for index, identity in enumerate(identities):
                    if same_product(resolved, identity):
                        score = max(score, len(identities) - index)
        if score:
            matches.append((score, candidate))
    if matches:
        matches.sort(key=lambda item: item[0], reverse=True)
        top_score = matches[0][0]
        top_matches = [candidate for score, candidate in matches if score == top_score]
        if len(top_matches) > 1 and any(
            candidate.data != top_matches[0].data for candidate in top_matches[1:]
        ):
            warnings.append("ambiguous_json_ld: multiple matching Product nodes")
        return matches[0][1], warnings
    if candidates:
        warnings.append("unmatched_json_ld: no Product matches URL identity")
    return None, warnings


def text_value(value: JsonValue) -> str | None:
    return (
        str(value) if isinstance(value, str | int | float) and not isinstance(value, bool) else None
    )
