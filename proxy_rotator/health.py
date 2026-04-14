"""Optional health-check utilities backed by httpx.

Imported lazily so the library works without ``httpx`` installed. Install
the ``health`` extra to enable: ``pip install proxy-rotator[health]``.
"""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from proxy_rotator.integrations import httpx_proxy_kwargs
from proxy_rotator.pool import ProxyPool
from proxy_rotator.proxy import Proxy

DEFAULT_CHECK_URL = "https://httpbin.org/ip"


async def _probe_one(
    proxy: Proxy,
    url: str,
    timeout: float,
) -> bool:
    try:
        import httpx  # local import: optional dep
    except ImportError as e:
        raise RuntimeError(
            "httpx is required for health checks. "
            "Install with `pip install proxy-rotator[health]`."
        ) from e

    try:
        async with httpx.AsyncClient(
            timeout=timeout, **httpx_proxy_kwargs(proxy)
        ) as client:
            r = await client.get(url)
            return r.status_code < 500 and r.status_code != 407
    except Exception:
        return False


async def check_pool(
    pool: ProxyPool,
    url: str = DEFAULT_CHECK_URL,
    timeout: float = 10.0,
    concurrency: int = 10,
    probe: Callable[[Proxy, str, float], Awaitable[bool]] | None = None,
) -> dict[Proxy, bool]:
    """Probe every proxy in the pool and mark failures via ``pool.release``.

    Args:
        pool: the pool whose proxies to test.
        url: endpoint to fetch; anything with a 2xx/3xx/4xx is healthy.
        timeout: per-probe timeout seconds.
        concurrency: max simultaneous probes.
        probe: optional async callable ``(proxy, url, timeout) -> bool``.
            Override for unit tests.

    Returns a dict mapping each proxy to its probe result.
    """
    probe_fn = probe or _probe_one
    sem = asyncio.Semaphore(concurrency)

    async def bound(p: Proxy) -> tuple[Proxy, bool]:
        async with sem:
            try:
                ok = await probe_fn(p, url, timeout)
            except Exception:
                ok = False
            pool.release(p, success=ok)
            return p, ok

    results = await asyncio.gather(*(bound(p) for p in pool.proxies))
    return dict(results)
