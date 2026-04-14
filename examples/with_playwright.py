"""Use proxy-rotator with Playwright: one proxy per browser context.

Run:
    pip install proxy-rotator playwright
    playwright install firefox
    python -m examples.with_playwright
"""

from __future__ import annotations

import asyncio

from playwright.async_api import async_playwright

from proxy_rotator import ProxyPool, playwright_proxy_kwargs


async def main() -> None:
    pool = ProxyPool(
        [
            "http://user:pw@1.2.3.4:8080",
            "http://user:pw@5.6.7.8:8080",
        ]
    )

    async with async_playwright() as p:
        browser = await p.firefox.launch(headless=True)

        # Bind a sticky proxy to a session key so the same identity
        # persists across pages in one "user" session.
        session_proxy = pool.sticky("session-alpha")
        context = await browser.new_context(**playwright_proxy_kwargs(session_proxy))

        try:
            page = await context.new_page()
            await page.goto("https://httpbin.org/ip")
            print(await page.content())
            pool.release(session_proxy, success=True)
        except Exception:
            pool.release(session_proxy, success=False)
            raise
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
