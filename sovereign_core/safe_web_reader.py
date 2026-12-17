"""Bounded public-web text retrieval for the local browser plugin.

Uses direct pinned-IP connections, validates every DNS answer and redirect, and
never forwards cookies, browser profiles, proxy credentials or authorization.
"""
from __future__ import annotations

import http.client
import html
import ipaddress
import socket
import ssl
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

MAX_BODY = 1_000_000
MAX_TEXT = 12_000
TIMEOUT = 8
MAX_REDIRECTS = 3


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.title_parts = []
        self.in_title = False
        self.skip_depth = 0
        self.skip_tags = {"script", "style", "noscript", "svg", "canvas", "iframe", "form", "nav", "footer"}

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag in self.skip_tags:
            self.skip_depth += 1
        if tag in {"p", "div", "br", "li", "h1", "h2", "h3", "tr"} and not self.skip_depth:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag in self.skip_tags and self.skip_depth:
            self.skip_depth -= 1
        if tag in {"p", "div", "br", "li", "h1", "h2", "h3", "tr"} and not self.skip_depth:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        if not self.skip_depth:
            self.parts.append(data)


def _validated_target(url: str):
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise ValueError("Page URLs must be no longer than 2048 characters.")
    parsed = urlsplit(url)
    if parsed.scheme.casefold() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only public HTTP and HTTPS pages can be read.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing credentials are not permitted.")
    try:
        port = parsed.port or (443 if parsed.scheme.casefold() == "https" else 80)
        host = parsed.hostname.encode("idna").decode("ascii")
    except (ValueError, UnicodeError) as exc:
        raise ValueError("The page URL is malformed.") from exc
    expected_port = 443 if parsed.scheme.casefold() == "https" else 80
    if port != expected_port:
        raise ValueError("Only standard HTTP and HTTPS ports are permitted.")
    try:
        literal = ipaddress.ip_address(host)
        addresses = [str(literal)]
    except ValueError:
        try:
            answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError("The public page hostname could not be resolved.") from exc
        addresses = sorted({answer[4][0] for answer in answers})
    if not addresses:
        raise ValueError("The public page hostname has no address.")
    parsed_ips = [ipaddress.ip_address(address.split("%", 1)[0]) for address in addresses]
    if any(not address.is_global for address in parsed_ips):
        raise ValueError("Private, local, reserved and link-local network destinations are blocked.")
    if len(addresses) > 8:
        raise ValueError("The hostname returned too many network addresses to validate safely.")
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    return parsed, host, port, addresses, path


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, port, address):
        super().__init__(host, port, timeout=TIMEOUT)
        self.address = address

    def connect(self):
        self.sock = socket.create_connection((self.address, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, port, address):
        super().__init__(host, port, timeout=TIMEOUT, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        raw = socket.create_connection((self.address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


def _request(parsed, host, port, addresses, path):
    last_error = None
    for address in addresses:
        connection = (
            _PinnedHTTPSConnection(host, port, address)
            if parsed.scheme.casefold() == "https"
            else _PinnedHTTPConnection(host, port, address)
        )
        try:
            connection.request(
                "GET", path,
                headers={
                    "Host": (f"[{host}]" if ":" in host else host),
                    "User-Agent": "SovereignOS-ReadOnly/1.0",
                    "Accept": "text/html,text/plain;q=0.9",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                },
            )
            response = connection.getresponse()
            return connection, response
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            last_error = exc
            connection.close()
    raise ValueError("The public page could not be retrieved safely.") from last_error


def fetch_public_page_text(url: str) -> dict:
    """Retrieve a bounded page without browser state, credentials or active execution."""
    current = url
    previous_scheme = None
    for redirect in range(MAX_REDIRECTS + 1):
        parsed, host, port, addresses, path = _validated_target(current)
        scheme = parsed.scheme.casefold()
        if previous_scheme == "https" and scheme != "https":
            raise ValueError("HTTPS-to-HTTP redirects are blocked.")
        connection, response = _request(parsed, host, port, addresses, path)
        try:
            if response.status in {301, 302, 303, 307, 308}:
                location = response.getheader("Location")
                if not location or redirect >= MAX_REDIRECTS:
                    raise ValueError("The page exceeded the safe redirect limit.")
                current = urljoin(current, location)
                previous_scheme = scheme
                continue
            if response.status < 200 or response.status >= 300:
                raise ValueError(f"The public page returned HTTP {response.status}.")
            content_type = (response.getheader("Content-Type") or "").split(";", 1)[0].strip().casefold()
            if content_type not in {"text/html", "text/plain"}:
                raise ValueError("Only HTML and plain-text pages can be read.")
            length = response.getheader("Content-Length")
            if length and int(length) > MAX_BODY:
                raise ValueError("The public page exceeds the 1 MB read limit.")
            body = response.read(MAX_BODY + 1)
            if len(body) > MAX_BODY:
                raise ValueError("The public page exceeds the 1 MB read limit.")
            charset = "utf-8"
            try:
                content = body.decode(charset, errors="replace")
            except LookupError:
                content = body.decode("utf-8", errors="replace")
            if content_type == "text/html":
                parser = _TextExtractor()
                parser.feed(content)
                title = " ".join(" ".join(parser.title_parts).split())[:300]
                text = html.unescape(" ".join("".join(parser.parts).split()))[:MAX_TEXT]
            else:
                title = ""
                text = " ".join(content.split())[:MAX_TEXT]
            safe_url = urlunsplit((scheme, parsed.netloc, parsed.path, "", ""))
            return {
                "url": safe_url,
                "title": title,
                "text": text,
                "truncated": len(text) >= MAX_TEXT or len(body) >= MAX_BODY,
            }
        finally:
            connection.close()
    raise ValueError("The public page could not be retrieved safely.")
