"""Which HTTP requests the local service will answer at all.

The service is a plain HTTP server on the user's machine, and every web page
the user has open can send requests to it.  Two checks keep those pages out:

* **Host.**  DNS rebinding points an attacker's domain name at 127.0.0.1, so
  the browser treats the service as that domain and lets the page read every
  answer.  The browser still sends the attacker's name in ``Host``, so only
  names that mean this machine are answered: IP literals (a rebinding needs a
  domain name), ``localhost``, this computer's own host name, and whatever the
  operator lists in ``web.allowed_hosts``.
* **Origin.**  A cross-site ``fetch`` or form POST needs no rebinding at all.
  Browsers send ``Origin`` on every such request, so a request whose ``Origin``
  is not the address it was sent to is refused.  A request without ``Origin``
  comes from a program (the CLI, the ``rommarcade://`` handler, the Tauri
  probe), not from a page, and is allowed.

On top of those, a JSON body sent as one of the content types a page may send
without a CORS preflight (``text/plain``, a form) is refused, so a browser that
omits ``Origin`` still cannot drive the API.
"""

from __future__ import annotations

import ipaddress
import socket
import urllib.parse
from typing import Iterable

#: The content types a page can send cross-site without a preflight.
SIMPLE_CONTENT_TYPES = frozenset({
    "text/plain",
    "application/x-www-form-urlencoded",
    "multipart/form-data",
})

_DEFAULT_PORTS = {"http": 80, "https": 443}


def _split_host(value: str) -> tuple[str, int | None]:
    """``("example", 8790)`` from ``example:8790``, ``[::1]:8790`` or ``example``."""
    text = (value or "").strip().lower()
    if text.startswith("["):
        end = text.find("]")
        if end < 0:
            return text, None
        name, rest = text[1:end], text[end + 1:]
        port_text = rest[1:] if rest.startswith(":") else ""
    elif text.count(":") == 1:
        name, port_text = text.split(":", 1)
    else:
        # No port, or a bare IPv6 address without brackets.
        name, port_text = text, ""
    try:
        port = int(port_text) if port_text else None
    except ValueError:
        port = None
    return name.rstrip("."), port


def _is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def local_names(bind: str = "") -> set[str]:
    """The names that mean this machine, computed once per server."""
    names: set[str] = set()
    try:
        hostname = socket.gethostname().strip().lower().rstrip(".")
    except OSError:
        hostname = ""
    if hostname:
        names.add(hostname)
        short = hostname.split(".", 1)[0]
        names.add(short)
        names.add(short + ".local")
    bind_name, _ = _split_host(bind)
    if bind_name and not _is_ip(bind_name):
        names.add(bind_name)
    return names


def host_allowed(host_header: str | None, extra_names: Iterable[str] = ()) -> bool:
    """Whether ``Host`` names this machine rather than someone else's domain."""
    if host_header is None or not host_header.strip():
        # HTTP/1.0 clients may leave it out; a browser never does.
        return True
    name, _ = _split_host(host_header)
    if not name:
        return False
    if _is_ip(name):
        return True
    if name == "localhost" or name.endswith(".localhost"):
        return True
    allowed = {str(item).strip().lower().rstrip(".") for item in extra_names if str(item).strip()}
    return name in allowed


def origin_allowed(origin: str | None, host_header: str | None) -> bool:
    """Whether a page's ``Origin`` is the address the request was sent to."""
    if origin is None:
        return True
    origin = origin.strip()
    if not origin or origin.lower() == "null":
        # `null` is a sandboxed frame, a file:// page or a redirect chain:
        # never the app itself.
        return False
    parts = urllib.parse.urlsplit(origin)
    scheme = (parts.scheme or "").lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        return False
    try:
        origin_port = parts.port or _DEFAULT_PORTS[scheme]
    except ValueError:
        return False
    host_name, host_port = _split_host(host_header or "")
    if not host_name:
        return False
    return parts.hostname.lower().rstrip(".") == host_name and origin_port == (host_port or _DEFAULT_PORTS[scheme])


def simple_content_type(content_type: str | None) -> bool:
    """Whether a body was sent as a type a page may send without a preflight."""
    media = (content_type or "").split(";", 1)[0].strip().lower()
    return media in SIMPLE_CONTENT_TYPES


def is_loopback(bind: str) -> bool:
    """Whether a bind address is reachable from this machine only."""
    name, _ = _split_host(bind)
    if name == "localhost":
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False
