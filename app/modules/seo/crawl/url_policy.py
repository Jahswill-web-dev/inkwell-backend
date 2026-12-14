from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlsplit, urlunsplit

from app.core.exceptions import AppError


def normalize_website_url(value: str) -> tuple[str, str]:
    raw = value.strip()
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError as exc:
        raise _invalid_url() from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise _invalid_url()
    if parsed.username or parsed.password or port is not None:
        raise _invalid_url()
    host = parsed.hostname.rstrip(".").lower()
    try:
        host = host.encode("idna").decode("ascii")
        ipaddress.ip_address(host)
    except (UnicodeError, ValueError):
        pass
    else:
        raise _invalid_url()
    if host == "localhost" or host.endswith(".localhost") or "." not in host:
        raise _invalid_url()
    if len(host) > 253 or any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in host.split(".")
    ):
        raise _invalid_url()
    return f"{parsed.scheme}://{host}", host


def allowed_hosts(hostname: str) -> set[str]:
    return {hostname}


def validate_target(url: str, hosts: set[str]) -> str:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise _invalid_url() from exc
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname not in hosts
        or parsed.username
        or parsed.password
        or port is not None
    ):
        raise _invalid_url()
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))


def resolve_public_address(hostname: str, port: int) -> str:
    addresses = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    if not addresses:
        raise ValueError("The hostname has no address")
    resolved = [ipaddress.ip_address(item[4][0]) for item in addresses]
    if any(not address.is_global for address in resolved):
        raise ValueError("The hostname resolves to a non-public address")
    return str(resolved[0])


def _invalid_url() -> AppError:
    return AppError(
        status_code=422, code="invalid_website_url", message="Enter a public website URL"
    )
