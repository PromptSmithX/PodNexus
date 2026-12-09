from pathlib import Path

from selectolax.parser import HTMLParser

from app.crawlers.parsing.document import load_registry


def test_registry_rules_match_fixtures():
    backend = Path(__file__).resolve().parents[3]
    registry = load_registry(backend / "app/crawlers/sources/pawfecthouse/selectors.yaml")
    assert registry.verified is False
    synthetic = [
        HTMLParser(path.read_text(encoding="utf-8"))
        for path in (backend / "tests/fixtures/pawfecthouse").glob("*.html")
    ]
    live = [
        HTMLParser(path.read_text(encoding="utf-8"))
        for path in (backend / "tests/fixtures/pawfecthouse_live").glob("*.html")
    ]
    for name, rule in registry.rules.items():
        assert rule.mode in {"text", "attr", "json", "html"} and rule.cardinality
        assert rule.attr if rule.mode == "attr" else rule.attr is None
        selectors = [rule.selector, *rule.fallback]
        if rule.verified:
            assert any(
                tree.css(sel)
                if rule.scope == "document"
                else any(root.css(sel) for root in tree.css(rule.scope))
                for tree in live
                for sel in selectors
            ), f"verified rule {name} did not match pawfecthouse_live"
        else:
            assert any(
                tree.css(sel)
                if rule.scope == "document"
                else any(root.css(sel) for root in tree.css(rule.scope))
                for tree in synthetic
                for sel in selectors
            ), f"unverified rule {name} did not match synthetic fixtures"
