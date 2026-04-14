"""Use proxy-rotator with httpx.AsyncClient.

Run:
    pip install 'proxy-rotator[health]'
    python -m examples.with_httpx
"""

from __future__ import annotations

import asyncio

import httpx

from proxy_rotator import ProxyPool, httpx_proxy_kwargs


async def main() -> None:
    pool = ProxyPool(
        [
            "http://user:pw@1.2.3.4:8080",
            "http://user:pw@5.6.7.8:8080",
        ],
        cooldown_seconds=30.0,
    )

    urls_to_fetch = ["https://httpbin.org/ip"] * 5

    for url in urls_to_fetch:
        async with pool.aget() as proxy:
            try:
                async with httpx.AsyncClient(
                    timeout=10.0, **httpx_proxy_kwargs(proxy)
                ) as client:
                    r = await client.get(url)
                    print(f"{proxy}  ->  {r.status_code}")
            except Exception as e:
                print(f"{proxy}  ->  error: {type(e).__name__}")
                raise


if __name__ == "__main__":
    asyncio.run(main())
