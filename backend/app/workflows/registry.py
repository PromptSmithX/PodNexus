"""Lazy ServiceRegistry loader for workflow stage handlers and API routes."""

from dataclasses import dataclass
from importlib import import_module
from typing import Any

from app.workflows.contracts import (
    CreativeService,
    IntelligenceService,
    ServiceRegistry,
    SupplierMatchingService,
    VisualService,
)
from app.workflows.errors import WorkflowControlError

_SERVICE_SPECS: tuple[tuple[str, str, str], ...] = (
    ("intelligence", "app.intelligence.service", "IntelligenceServiceImpl"),
    ("suppliers", "app.suppliers.matching", "SupplierMatchingServiceImpl"),
    ("creative", "app.creative.service", "CreativeServiceImpl"),
    ("visuals", "app.workflows.visuals", "VisualServiceImpl"),
)


@dataclass
class LazyServiceRegistry:
    intelligence: IntelligenceService
    suppliers: SupplierMatchingService
    creative: CreativeService
    visuals: VisualService


def _load_service(module_path: str, class_name: str) -> Any:
    try:
        module = import_module(module_path)
        cls = getattr(module, class_name)
        return cls()
    except (ModuleNotFoundError, AttributeError) as exc:
        raise WorkflowControlError(
            503,
            "service_unavailable",
            f"Required workflow service {module_path}:{class_name} is not available",
            {"module": module_path, "class": class_name},
        ) from exc


def default_registry() -> ServiceRegistry:
    loaded = {
        field: _load_service(module_path, class_name)
        for field, module_path, class_name in _SERVICE_SPECS
    }
    return LazyServiceRegistry(
        intelligence=loaded["intelligence"],
        suppliers=loaded["suppliers"],
        creative=loaded["creative"],
        visuals=loaded["visuals"],
    )


def get_registry() -> ServiceRegistry:
    return default_registry()
