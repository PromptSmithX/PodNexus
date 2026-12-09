import hashlib
import json
import re

from app.schemas.creative import ProductIdeaSpecV1


def tokens(value: str) -> set[str]:
    return set(re.findall(r"\w+", value.casefold())) - {
        "a",
        "an",
        "the",
        "and",
        "of",
        "mock",
        "synthetic",
    }


def canonical_parts(spec: ProductIdeaSpecV1, product_type: str) -> dict[str, list[str]]:
    return {
        "product_type": sorted(tokens(product_type)),
        "audience": sorted(tokens(spec.target.niche + " " + spec.target.recipient)),
        "story": sorted(tokens(spec.concept.story)),
        "composition": sorted(tokens(" ".join(v.strategy for v in spec.layout.layout_variants))),
        "mechanisms": sorted(
            {f.type + (":repeated" if f.repeat_by else "") for f in spec.personalization.fields}
        ),
    }


def fingerprint(spec: ProductIdeaSpecV1, product_type: str) -> str:
    return hashlib.sha256(
        json.dumps(canonical_parts(spec, product_type), sort_keys=True).encode()
    ).hexdigest()


def comparison(left: ProductIdeaSpecV1, right: ProductIdeaSpecV1) -> dict[str, object]:
    a = tokens(left.title_en + " " + left.concept.story)
    b = tokens(right.title_en + " " + right.concept.story)
    return {
        "jaccard": len(a & b) / len(a | b) if a | b else 1.0,
        "shared": sorted(a & b),
        "left_only": sorted(a - b),
        "right_only": sorted(b - a),
    }
