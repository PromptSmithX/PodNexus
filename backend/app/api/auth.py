"""Demo-grade API key RBAC; replace with organization authentication before deployment."""

from dataclasses import dataclass
from hmac import compare_digest
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Request
from pydantic_settings import BaseSettings, SettingsConfigDict


class APISettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    api_keys: str = ""
    dev_demo_role: Literal["researcher", "admin"] = "researcher"
    frontend_origin: str = "http://localhost:3000"


@dataclass(frozen=True)
class Principal:
    role: Literal["researcher", "admin"]
    identity: str


class AuthenticationNotConfigured(HTTPException):
    code = "auth_not_configured"

    def __init__(self) -> None:
        super().__init__(401, "API authentication is not configured")


def require_auth_configuration(settings: APISettings) -> None:
    if settings.app_env != "development" and not settings.api_keys.strip():
        raise AuthenticationNotConfigured()


def authenticate(request: Request) -> Principal:
    settings = APISettings()
    require_auth_configuration(settings)
    configured = settings.api_keys.strip()
    supplied = request.headers.get("X-API-Key")
    if configured:
        for entry in configured.split(","):
            parts = entry.strip().split(":", 2)
            if len(parts) != 3:
                continue
            key, role, identity = parts
            if (
                key
                and supplied is not None
                and compare_digest(supplied.encode(), key.encode())
                and identity
            ):
                if role == "admin":
                    return Principal(role="admin", identity=identity)
                if role == "researcher":
                    return Principal(role="researcher", identity=identity)
        raise HTTPException(401, "A valid X-API-Key is required")
    if settings.app_env == "development" and supplied is None:
        request.state.demo_mode = True
        return Principal(
            settings.dev_demo_role,
            "demo-admin" if settings.dev_demo_role == "admin" else "demo-researcher",
        )
    raise HTTPException(401, "A valid X-API-Key is required")


def require_admin(principal: Annotated[Principal, Depends(authenticate)]) -> Principal:
    if principal.role != "admin":
        raise HTTPException(403, "Admin authentication is required for mutations")
    return principal


Admin = Annotated[Principal, Depends(require_admin)]
