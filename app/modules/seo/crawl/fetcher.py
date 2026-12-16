from __future__ import annotations

import asyncio
import http.client
import socket
import ssl
import zlib
from dataclasses import dataclass, field
from time import perf_counter
from urllib.parse import urljoin, urlsplit

from app.modules.seo.crawl.url_policy import resolve_public_address, validate_target


@dataclass(frozen=True)
class FetchResult:
    requested_url: str
    final_url: str
    status_code: int
    content_type: str
    body: bytes
    redirect_count: int
    headers: dict[str, str] = field(default_factory=dict)
    redirect_path: tuple[str, ...] = ()
    ttfb_ms: int = 0
    transfer_bytes: int = 0


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, address: str, port: int, timeout: float) -> None:
        super().__init__(host, port=port, timeout=timeout)
        self.address = address

    def connect(self) -> None:
        self.sock = socket.create_connection((self.address, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, address: str, port: int, timeout: float) -> None:
        self.audit_context = ssl.create_default_context()
        super().__init__(host, port=port, timeout=timeout, context=self.audit_context)
        self.address = address

    def connect(self) -> None:
        sock = socket.create_connection((self.address, self.port), self.timeout)
        self.sock = self.audit_context.wrap_socket(sock, server_hostname=self.host)


class SafeFetcher:
    def __init__(
        self,
        hosts: set[str],
        *,
        timeout: float = 8,
        max_bytes: int = 1_000_000,
        delay_seconds: float = 0.5,
    ) -> None:
        self.hosts = hosts
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.delay_seconds = delay_seconds
        self._request_lock = asyncio.Lock()
        self._next_request = 0.0

    async def get(self, url: str) -> FetchResult:
        async with self._request_lock:
            loop = asyncio.get_running_loop()
            await asyncio.sleep(max(0.0, self._next_request - loop.time()))
            self._next_request = loop.time() + self.delay_seconds
            return await asyncio.to_thread(self._get, url)

    def _get(self, url: str) -> FetchResult:
        requested = validate_target(url, self.hosts)
        current = requested
        hops = []
        for redirects in range(6):
            parsed = urlsplit(current)
            assert parsed.hostname is not None
            port = 443 if parsed.scheme == "https" else 80
            address = resolve_public_address(parsed.hostname, port)
            connection: http.client.HTTPConnection
            if parsed.scheme == "https":
                connection = _PinnedHTTPSConnection(parsed.hostname, address, port, self.timeout)
            else:
                connection = _PinnedHTTPConnection(parsed.hostname, address, port, self.timeout)
            try:
                path = parsed.path or "/"
                if parsed.query:
                    path += "?" + parsed.query
                started = perf_counter()
                connection.request(
                    "GET",
                    path,
                    headers={
                        "Host": parsed.hostname,
                        "User-Agent": "InkwellAudit/0.1",
                        "Accept-Encoding": "gzip, identity",
                    },
                )
                response = connection.getresponse()
                ttfb = round((perf_counter() - started) * 1000)
                if response.status in {301, 302, 303, 307, 308}:
                    location = response.getheader("Location")
                    if not location:
                        raise ValueError("Redirect has no Location header")
                    next_url = validate_target(urljoin(current, location), self.hosts)
                    if urlsplit(next_url).hostname != parsed.hostname:
                        raise ValueError(
                            "Redirect crosses the website host; add its final URL instead"
                        )
                    hops.append(current)
                    if next_url in hops:
                        raise ValueError("Redirect loop")
                    current = next_url
                    continue
                encoding = response.getheader("Content-Encoding", "identity").lower()
                if encoding not in ("gzip", "identity"):
                    raise ValueError("Response uses an unsupported content encoding")
                body = response.read(self.max_bytes + 1)
                if len(body) > self.max_bytes:
                    raise ValueError("Response exceeds audit size limit")
                size = len(body)
                if encoding == "gzip":
                    decoder = zlib.decompressobj(31)
                    try:
                        body = decoder.decompress(body, self.max_bytes + 1)
                    except zlib.error as exc:
                        raise ValueError("Invalid gzip response") from exc
                    if len(body) > self.max_bytes or not decoder.eof or decoder.unused_data:
                        raise ValueError("Invalid or oversized gzip response")
                headers = {
                    k: response.getheader(k, "")[:1024]
                    for k in (
                        "cache-control",
                        "x-robots-tag",
                        "etag",
                        "last-modified",
                        "content-encoding",
                        "content-language",
                        "vary",
                        "content-security-policy",
                    )
                }
                return FetchResult(
                    headers=headers,
                    ttfb_ms=ttfb,
                    redirect_path=tuple([*hops, current]),
                    transfer_bytes=size,
                    requested_url=requested,
                    final_url=current,
                    status_code=response.status,
                    content_type=response.getheader("Content-Type", ""),
                    body=body,
                    redirect_count=redirects,
                )
            finally:
                connection.close()
        raise ValueError("Too many redirects")
