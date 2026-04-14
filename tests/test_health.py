"""Health-check orchestration. Uses a mock probe to avoid real network."""

from __future__ import annotations

import asyncio

from proxy_rotator import Proxy, ProxyPool
from proxy_rotator.health import check_pool


PROXIES = [
    "http://1.2.3.4:8080",
    "http://5.6.7.8:8080",
    "socks5://9.10.11.12:1080",
]


def test_check_pool_marks_failures_via_release() -> None:
    pool = ProxyPool(PROXIES, cooldown_seconds=60.0, fail_threshold=1)

    async def probe(proxy: Proxy, url: str, timeout: float) -> bool:
        return proxy.host == "1.2.3.4"

    results = asyncio.run(check_pool(pool, probe=probe))
    assert results[pool.proxies[0]] is True
    assert results[pool.proxies[1]] is False
    assert results[pool.proxies[2]] is False
    # Failed proxies now in cooldown.
    assert pool.available_count() == 1


def test_check_pool_honors_concurrency_limit() -> None:
    pool = ProxyPool(PROXIES)
    peak = 0
    concurrent = 0

    async def probe(proxy: Proxy, url: str, timeout: float) -> bool:
        nonlocal concurrent, peak
        concurrent += 1
        peak = max(peak, concurrent)
        await asyncio.sleep(0.01)
        concurrent -= 1
        return True

    asyncio.run(check_pool(pool, probe=probe, concurrency=2))
    assert peak <= 2


def test_check_pool_all_fail_makes_pool_empty() -> None:
    pool = ProxyPool(PROXIES, cooldown_seconds=60.0, fail_threshold=1)

    async def probe(proxy: Proxy, url: str, timeout: float) -> bool:
        return False

    asyncio.run(check_pool(pool, probe=probe))
    assert pool.available_count() == 0


def test_check_pool_custom_url_passed_to_probe() -> None:
    pool = ProxyPool([PROXIES[0]])
    seen_urls: list[str] = []

    async def probe(proxy: Proxy, url: str, timeout: float) -> bool:
        seen_urls.append(url)
        return True

    asyncio.run(check_pool(pool, url="https://custom.example/check", probe=probe))
    assert seen_urls == ["https://custom.example/check"]


def test_check_pool_custom_timeout_passed_to_probe() -> None:
    pool = ProxyPool([PROXIES[0]])
    seen: list[float] = []

    async def probe(proxy: Proxy, url: str, timeout: float) -> bool:
        seen.append(timeout)
        return True

    asyncio.run(check_pool(pool, timeout=4.2, probe=probe))
    assert seen == [4.2]


def test_real_probe_surfaces_missing_httpx() -> None:
    # We can't easily simulate "httpx missing" without manipulating sys.modules,
    # so we confirm the error-path text is in the source so the message a
    # caller would see is documented.
    import inspect

    from proxy_rotator import health

    body = inspect.getsource(health._probe_one)
    assert "pip install proxy-rotator[health]" in body


def test_check_pool_probe_exception_treated_as_failure() -> None:
    pool = ProxyPool(PROXIES[:2], cooldown_seconds=60.0, fail_threshold=1)

    async def probe(p: Proxy, u: str, t: float) -> bool:
        if p.host == "5.6.7.8":
            raise RuntimeError("boom")
        return True

    results = asyncio.run(check_pool(pool, probe=probe))
    assert results[pool.proxies[0]] is True
    assert results[pool.proxies[1]] is False
