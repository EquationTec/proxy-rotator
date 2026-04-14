"""Proxy dataclass with URL parsing."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import quote, unquote, urlparse

VALID_SCHEMES = frozenset({"http", "https", "socks4", "socks5", "socks5h"})


@dataclass
class Proxy:
    """A single proxy endpoint.

    Fields normalized: scheme lowercased, port int, credentials URL-decoded
    so encoded/decoded forms compare equal.
    """

    scheme: str
    host: str
    port: int
    username: str | None = None
    password: str | None = None
    tags: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        self.scheme = self.scheme.lower()
        if self.scheme not in VALID_SCHEMES:
            raise ValueError(
                f"unsupported proxy scheme {self.scheme!r}; "
                f"expected one of {sorted(VALID_SCHEMES)}"
            )
        if not self.host:
            raise ValueError("proxy host is required")
        if not 0 < self.port < 65536:
            raise ValueError(f"invalid proxy port {self.port}")
        for field_name, val in (("username", self.username), ("password", self.password)):
            if val is not None and any(c in val for c in "\r\n\0\t"):
                raise ValueError(f"control character in proxy {field_name}")
        self.tags = frozenset(self.tags)

    @classmethod
    def parse(cls, url: str, tags: frozenset[str] | None = None) -> Proxy:
        """Parse a proxy URL such as ``socks5://user:pass@1.2.3.4:1080``."""
        parsed = urlparse(url.strip())
        if not parsed.scheme or not parsed.hostname or parsed.port is None:
            raise ValueError(f"cannot parse proxy URL {url!r}")
        return cls(
            scheme=parsed.scheme,
            host=parsed.hostname,
            port=parsed.port,
            username=unquote(parsed.username) if parsed.username else None,
            password=unquote(parsed.password) if parsed.password else None,
            tags=tags or frozenset(),
        )

    @property
    def url(self) -> str:
        """Return a proxy URL safe for client libraries."""
        auth = ""
        if self.username is not None:
            user = quote(self.username, safe="")
            if self.password is not None:
                pwd = quote(self.password, safe="")
                auth = f"{user}:{pwd}@"
            else:
                auth = f"{user}@"
        host_part = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.scheme}://{auth}{host_part}:{self.port}"

    @property
    def safe_url(self) -> str:
        """Proxy URL with credentials redacted. Use in logs."""
        auth = ""
        if self.username is not None:
            auth = f"{self.username}:***@" if self.password is not None else f"{self.username}@"
        host_part = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.scheme}://{auth}{host_part}:{self.port}"

    def __str__(self) -> str:
        return self.safe_url

    def __repr__(self) -> str:
        return f"Proxy({self.safe_url!r})"

    def __hash__(self) -> int:
        # Credentials excluded from hash on purpose: rotating a proxy password
        # should not detach it from its cooldown/stats state.
        return hash((self.scheme, self.host, self.port))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Proxy):
            return NotImplemented
        return (self.scheme, self.host, self.port) == (other.scheme, other.host, other.port)
