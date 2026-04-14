"""Integration helper kwargs shapes."""

from __future__ import annotations

from proxy_rotator import (
    Proxy,
    httpx_proxy_kwargs,
    playwright_proxy_kwargs,
    requests_proxies_dict,
)


def test_httpx_kwargs_plain() -> None:
    p = Proxy.parse("http://1.2.3.4:8080")
    kw = httpx_proxy_kwargs(p)
    assert kw == {"proxy": "http://1.2.3.4:8080"}


def test_httpx_kwargs_with_creds() -> None:
    p = Proxy.parse("socks5://user:pw@1.2.3.4:1080")
    kw = httpx_proxy_kwargs(p)
    assert kw["proxy"] == "socks5://user:pw@1.2.3.4:1080"


def test_requests_dict_maps_both_schemes() -> None:
    p = Proxy.parse("http://1.2.3.4:8080")
    d = requests_proxies_dict(p)
    assert d == {"http": "http://1.2.3.4:8080", "https": "http://1.2.3.4:8080"}


def test_playwright_kwargs_plain() -> None:
    p = Proxy.parse("http://1.2.3.4:8080")
    kw = playwright_proxy_kwargs(p)
    assert kw == {"proxy": {"server": "http://1.2.3.4:8080"}}


def test_playwright_kwargs_with_creds_uses_separate_fields() -> None:
    p = Proxy.parse("http://user:pw@1.2.3.4:8080")
    kw = playwright_proxy_kwargs(p)
    assert kw == {
        "proxy": {
            "server": "http://1.2.3.4:8080",
            "username": "user",
            "password": "pw",
        }
    }


def test_playwright_kwargs_never_embeds_creds_in_server() -> None:
    p = Proxy.parse("http://user:secret@1.2.3.4:8080")
    kw = playwright_proxy_kwargs(p)
    assert "user" not in kw["proxy"]["server"]
    assert "secret" not in kw["proxy"]["server"]
