import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from app.core.logging import SENSITIVE
from app.crawlers.base.errors import PolicyBlocked

Resolver = Callable[[str, int], Awaitable[list[str]]]


async def resolve_host(host: str, port: int) -> list[str]:
    records = await asyncio.to_thread(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(record[4][0]) for record in records))


class UrlGuard:
    def __init__(
        self, resolver: Resolver = resolve_host, *, allow_query_tokens: bool = False
    ) -> None:
        self.resolver = resolver
        # Browser asset hosts (e.g. personalization SDKs) carry the page's own public shop
        # token in the query string; only those requests may opt in.
        self.allow_query_tokens = allow_query_tokens

    async def validate(self, url: str, allowed_hosts: list[str]) -> str:
        from urllib.parse import parse_qsl

        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").encode("idna").decode("ascii").lower()
            port = parts.port or (443 if parts.scheme == "https" else 80)
        except (ValueError, UnicodeError) as exc:
            raise PolicyBlocked("invalid URL") from exc
        if parts.scheme not in {"http", "https"} or not host or parts.username or parts.password:
            raise PolicyBlocked("only http/https without credentials are allowed")
        if port not in {80, 443}:
            raise PolicyBlocked("nonstandard port is not approved")
        hosts = {item.encode("idna").decode("ascii").lower() for item in allowed_hosts}
        if host not in hosts:
            raise PolicyBlocked("host is not allowlisted")
        if not self.allow_query_tokens and any(
            SENSITIVE.search(key) for key, _ in parse_qsl(parts.query)
        ):
            raise PolicyBlocked("credential-bearing query is not allowed")
        try:
            addresses = await self.resolver(host, port)
            if not addresses:
                raise PolicyBlocked("host did not resolve")
            for address in addresses:
                ip = ipaddress.ip_address(address)
                if (
                    not ip.is_global
                    or ip.is_multicast
                    or ip.is_reserved
                    or ip.is_loopback
                    or ip.is_link_local
                    or ip.is_private
                    or getattr(ip, "ipv4_mapped", None) is not None
                ):
                    raise PolicyBlocked("non-public IP address blocked")
        except (OSError, ValueError) as exc:
            raise PolicyBlocked("DNS validation failed") from exc
        # Pin the validated address in HttpFetcher to avoid DNS rebinding between check and connect.
        return addresses[0]
