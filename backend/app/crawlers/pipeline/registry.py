from collections.abc import Callable

from app.crawlers.base.adapter import SourceAdapter
from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fetcher import Fetcher

AdapterFactory = Callable[[Fetcher, ExtractionContext], SourceAdapter]
_factories: dict[str, AdapterFactory] = {}


def register(domain: str, factory: AdapterFactory) -> None:
    """Register an adapter with one line: register('example.com', ExampleAdapter)."""
    _factories[domain.lower()] = factory


def register_default_adapters() -> None:
    """Register built-in source adapters (idempotent)."""
    from app.crawlers.sources.pawfecthouse import build_adapter

    register("pawfecthouse.com", build_adapter)


def factory_for(domain: str) -> AdapterFactory:
    try:
        return _factories[domain.lower()]
    except KeyError:
        raise ValueError(f"no adapter registered for {domain}") from None
