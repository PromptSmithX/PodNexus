from pathlib import Path

from selectolax.parser import HTMLParser

from app.crawlers.parsing.document import load_registry


def test_registry_is_unverified_and_every_selector_matches_a_synthetic_fixture():
    backend = Path(__file__).resolve().parents[3]
    registry = load_registry(backend / "app/crawlers/sources/pawfecthouse/selectors.yaml")
    assert registry.verified is False
    fixtures = [
        HTMLParser(path.read_text(encoding="utf-8"))
        for path in (backend / "tests/fixtures/pawfecthouse").glob("*.html")
    ]
    for name, rule in registry.rules.items():
        assert rule.mode in {"text", "attr", "json", "html"} and rule.cardinality
        assert rule.attr if rule.mode == "attr" else rule.attr is None
        assert any(
            tree.css(rule.selector)
            if rule.scope == "document"
            else any(root.css(rule.selector) for root in tree.css(rule.scope))
            for tree in fixtures
        ), name
