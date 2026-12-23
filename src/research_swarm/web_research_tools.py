"""Bounded, read-only public-web retrieval tool for research specialists.

This is HTTP retrieval, not interactive browser automation. It rejects non-HTTPS
URLs, private/reserved destinations, redirects to unsafe hosts, and oversized
responses. It never submits forms, downloads files, or executes page content.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

from langchain_core.tools import tool

_MAX_BYTES = 2 * 1024 * 1024
_MAX_REDIRECTS = 3
_MAX_TEXT_CHARS = 12_000
_TIMEOUT_SECONDS = 12.0


def _validate_public_https_url(url: str) -> str:
    """Validate a URL and reject local, private, reserved, or non-HTTPS targets."""
    if not isinstance(url, str) or len(url) > 2048:
        raise ValueError("URL must be a string no longer than 2048 characters.")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Only absolute HTTPS URLs are allowed.")
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("URL credentials and non-standard ports are not allowed.")
    host = parsed.hostname.rstrip(".").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        raise ValueError("Local destinations are not allowed.")
    try:
        literal = ipaddress.ip_address(host)
        addresses = [literal]
    except ValueError:
        try:
            records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError("The public hostname could not be resolved.") from exc
        addresses = [ipaddress.ip_address(record[4][0]) for record in records]
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("Private, local, and reserved network destinations are blocked.")
    return url


@tool
def fetch_public_page(url: str) -> dict[str, str | int]:
    """Fetch and extract readable text from one public HTTPS webpage.

    Use this for primary-source reading. It is read-only and does not click,
    submit forms, authenticate, execute JavaScript, or follow unsafe redirects.
    """
    import httpx
    import trafilatura

    current_url = url
    headers = {"User-Agent": "ResearchSwarm/0.1 (+read-only public research)"}
    for redirect_count in range(_MAX_REDIRECTS + 1):
        _validate_public_https_url(current_url)
        with (
            httpx.Client(
                timeout=_TIMEOUT_SECONDS,
                follow_redirects=False,
                trust_env=False,
                headers=headers,
            ) as client,
            client.stream("GET", current_url) as response,
        ):
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location or redirect_count >= _MAX_REDIRECTS:
                        raise ValueError("Redirect limit reached or redirect target missing.")
                    current_url = urljoin(current_url, location)
                    continue
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                if not any(kind in content_type for kind in ("text/html", "text/plain", "application/xhtml")):
                    raise ValueError("Only HTML and plain-text pages are supported.")
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > _MAX_BYTES:
                        raise ValueError("Page exceeds the 2 MiB response limit.")
                    chunks.append(chunk)
                raw = b"".join(chunks)
                encoding = response.encoding or "utf-8"
                html = raw.decode(encoding, errors="replace")
                if "text/plain" in content_type:
                    extracted = html
                else:
                    extracted = trafilatura.extract(
                        html,
                        url=current_url,
                        include_comments=False,
                        include_tables=True,
                        favor_precision=True,
                    ) or ""
                if not extracted.strip():
                    raise ValueError("No readable page text could be extracted.")
                return {
                    "url": current_url,
                    "status_code": response.status_code,
                    "text": extracted[:_MAX_TEXT_CHARS],
                    "truncated": int(len(extracted) > _MAX_TEXT_CHARS),
                }
    raise ValueError("Redirect limit reached.")
