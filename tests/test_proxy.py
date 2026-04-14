"""Proxy dataclass + URL parsing."""

from __future__ import annotations

import pytest

from proxy_rotator import Proxy


def test_parse_plain_http() -> None:
    p = Proxy.parse("http://1.2.3.4:8080")
    assert p.scheme == "http"
    assert p.host == "1.2.3.4"
    assert p.port == 8080
    assert p.username is None
    assert p.password is None


def test_parse_with_creds() -> None:
    p = Proxy.parse("socks5://user:pw@5.6.7.8:1080")
    assert p.scheme == "socks5"
    assert p.username == "user"
    assert p.password == "pw"


def test_parse_url_encoded_creds() -> None:
    p = Proxy.parse("http://u%40example:pa%3Ass@1.2.3.4:8080")
    assert p.username == "u@example"
    assert p.password == "pa:ss"
    # round-trip re-encodes safely
    assert "%40" in p.url and "%3A" in p.url


def test_url_property_roundtrip() -> None:
    orig = "socks5://user:pw@host.example:1080"
    p = Proxy.parse(orig)
    assert p.url == orig


def test_safe_url_redacts_password() -> None:
    p = Proxy.parse("http://user:secret@1.2.3.4:8080")
    s = p.safe_url
    assert "secret" not in s
    assert "user" in s
    assert "***" in s


def test_str_uses_safe_url() -> None:
    p = Proxy.parse("http://user:secret@1.2.3.4:8080")
    assert "secret" not in str(p)


def test_equality_ignores_credentials() -> None:
    # Rotating a password shouldn't detach the proxy from its state.
    a = Proxy.parse("http://u:p1@1.2.3.4:8080")
    b = Proxy.parse("http://u:p2@1.2.3.4:8080")
    assert a == b
    assert hash(a) == hash(b)


def test_invalid_scheme_raises() -> None:
    with pytest.raises(ValueError):
        Proxy(scheme="ftp", host="1.2.3.4", port=21)


def test_invalid_port_raises() -> None:
    with pytest.raises(ValueError):
        Proxy(scheme="http", host="1.2.3.4", port=0)
    with pytest.raises(ValueError):
        Proxy(scheme="http", host="1.2.3.4", port=70000)


def test_parse_bad_url_raises() -> None:
    with pytest.raises(ValueError):
        Proxy.parse("not a url")
    with pytest.raises(ValueError):
        Proxy.parse("http://1.2.3.4")  # no port


def test_repr_does_not_leak_password() -> None:
    p = Proxy.parse("http://u:secret_pw@1.2.3.4:8080")
    assert "secret_pw" not in repr(p)


def test_repr_is_useful_for_debugging() -> None:
    p = Proxy.parse("http://u:secret_pw@1.2.3.4:8080")
    r = repr(p)
    assert "http" in r
    assert "1.2.3.4" in r
    assert "8080" in r
    assert "u" in r
    assert "***" in r


def test_rejects_control_chars_in_creds() -> None:
    with pytest.raises(ValueError):
        Proxy.parse("http://bad%0d%0ainj:pw@1.2.3.4:8080")
    with pytest.raises(ValueError):
        Proxy.parse("http://u:pw%0a@1.2.3.4:8080")


def test_ipv6_host_roundtrip() -> None:
    p = Proxy.parse("http://[::1]:8080")
    assert p.host == "::1"
    assert p.url == "http://[::1]:8080"
    assert "[::1]" in p.safe_url
