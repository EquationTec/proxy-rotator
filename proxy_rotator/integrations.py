"""Each returns kwargs for the target library. No runtime deps on httpx/requests/playwright."""

from __future__ import annotations

from proxy_rotator.proxy import Proxy


def httpx_proxy_kwargs(proxy: Proxy) -> dict:
    """Return kwargs for ``httpx.AsyncClient(**httpx_proxy_kwargs(proxy))``.

    Works for httpx 0.25+. Uses the ``proxy=`` constructor parameter.
    """
    return {"proxy": proxy.url}


def requests_proxies_dict(proxy: Proxy) -> dict[str, str]:
    """Return a ``proxies`` dict for ``requests.get(..., proxies=...)``.

    Maps both ``http`` and ``https`` keys to the same proxy URL so outbound
    requests of either scheme route through it.
    """
    return {"http": proxy.url, "https": proxy.url}


def playwright_proxy_kwargs(proxy: Proxy) -> dict:
    """Return kwargs for Playwright ``browser.launch(**kwargs)`` or
    ``new_context(**kwargs)``.

    Playwright's ``proxy`` dict uses a ``server`` field and separate
    ``username`` / ``password`` rather than embedding them in the URL.
    """
    spec: dict[str, str] = {"server": f"{proxy.scheme}://{proxy.host}:{proxy.port}"}
    if proxy.username is not None:
        spec["username"] = proxy.username
    if proxy.password is not None:
        spec["password"] = proxy.password
    return {"proxy": spec}
