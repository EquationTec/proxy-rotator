"""proxy-rotator: async-first proxy pool with health checks, cooldown, sticky sessions."""

from proxy_rotator.pool import ProxyPool, Strategy
from proxy_rotator.proxy import Proxy
from proxy_rotator.integrations import (
    httpx_proxy_kwargs,
    playwright_proxy_kwargs,
    requests_proxies_dict,
)

__version__ = "0.1.0"

__all__ = [
    "Proxy",
    "ProxyPool",
    "Strategy",
    "httpx_proxy_kwargs",
    "playwright_proxy_kwargs",
    "requests_proxies_dict",
]
