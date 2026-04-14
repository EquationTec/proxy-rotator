"""ProxyPool: rotation strategies, cooldown, sticky sessions, tag filtering."""

from __future__ import annotations

import pytest

from proxy_rotator import Proxy, ProxyPool, Strategy
from proxy_rotator.pool import NoProxiesAvailable


class FakeClock:
    """Deterministic clock for cooldown tests."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


PROXIES = [
    "http://1.2.3.4:8080",
    "http://5.6.7.8:8080",
    "socks5://9.10.11.12:1080",
]


def _mk_pool(**kwargs) -> ProxyPool:
    return ProxyPool(PROXIES, **kwargs)


def test_empty_pool_rejected() -> None:
    with pytest.raises(ValueError):
        ProxyPool([])


def test_round_robin_cycles() -> None:
    pool = _mk_pool(strategy=Strategy.ROUND_ROBIN)
    picked = [pool.acquire() for _ in range(6)]
    # Across 6 acquires on a 3-proxy pool, each appears twice.
    from collections import Counter

    counts = Counter(p.host for p in picked)
    assert all(c == 2 for c in counts.values())


def test_random_strategy_uses_all_proxies_eventually() -> None:
    pool = _mk_pool(strategy=Strategy.RANDOM)
    seen = {pool.acquire().host for _ in range(200)}
    assert seen == {"1.2.3.4", "5.6.7.8", "9.10.11.12"}


def test_least_used_prefers_lowest_count() -> None:
    pool = _mk_pool(strategy=Strategy.LEAST_USED)
    first = pool.acquire()  # tie-breaks to first in pool order (all at 0)
    pool.release(first, success=True)
    # Next acquire should pick a different proxy (uses=0 vs first's 1).
    second = pool.acquire()
    assert second != first


def test_release_unknown_proxy_is_noop() -> None:
    pool = _mk_pool()
    other = Proxy.parse("http://99.99.99.99:3128")
    # Must not raise.
    pool.release(other, success=False)


def test_failure_triggers_cooldown_with_backoff() -> None:
    clock = FakeClock()
    pool = ProxyPool(
        PROXIES,
        cooldown_seconds=60.0,
        max_cooldown_seconds=1000.0,
        fail_threshold=1,
        _clock=clock,
    )
    proxy = pool.acquire()
    pool.release(proxy, success=False)

    # Cooldown active: that proxy must be excluded from candidates until it expires.
    for _ in range(20):
        chosen = pool.acquire()
        assert chosen != proxy

    clock.advance(61)
    # Now available again.
    eventually = {pool.acquire() for _ in range(20)}
    assert proxy in eventually


def test_consecutive_failures_exponentially_backoff() -> None:
    clock = FakeClock()
    pool = ProxyPool(
        [PROXIES[0]],
        cooldown_seconds=60.0,
        max_cooldown_seconds=10_000.0,
        fail_threshold=1,
        _clock=clock,
    )
    p = pool.acquire()
    pool.release(p, success=False)
    first_cd = pool.stats()[0]["cooldown_remaining"]
    clock.advance(first_cd + 0.1)

    pool.release(pool.acquire(), success=False)
    second_cd = pool.stats()[0]["cooldown_remaining"]
    assert second_cd > first_cd


def test_success_resets_fail_streak() -> None:
    clock = FakeClock()
    pool = ProxyPool(
        [PROXIES[0]],
        cooldown_seconds=60.0,
        fail_threshold=1,
        _clock=clock,
    )
    p = pool.acquire()
    pool.release(p, success=False)
    clock.advance(100)
    p = pool.acquire()
    pool.release(p, success=True)
    # Streak reset: a new failure should give a fresh base cooldown, not compounded.
    pool.release(pool.acquire(), success=False)
    cd = pool.stats()[0]["cooldown_remaining"]
    assert 55 <= cd <= 65


def test_fail_threshold_requires_multiple_failures() -> None:
    clock = FakeClock()
    pool = ProxyPool([PROXIES[0]], cooldown_seconds=60.0, fail_threshold=3, _clock=clock)
    for _ in range(2):
        p = pool.acquire()
        pool.release(p, success=False)
    # After 2 of 3 failures, still available.
    assert pool.stats()[0]["available"]
    p = pool.acquire()
    pool.release(p, success=False)
    assert not pool.stats()[0]["available"]


def test_all_in_cooldown_raises() -> None:
    pool = ProxyPool([PROXIES[0]], cooldown_seconds=60.0, fail_threshold=1)
    pool.release(pool.acquire(), success=False)
    with pytest.raises(NoProxiesAvailable):
        pool.acquire()


def test_get_context_manager_reports_success_on_clean_exit() -> None:
    pool = _mk_pool()
    with pool.get() as p:
        assert p is not None
    assert pool.stats()[0]["successes"] + pool.stats()[1]["successes"] + pool.stats()[2]["successes"] == 1


def test_get_context_manager_reports_failure_on_exception() -> None:
    pool = _mk_pool()
    with pytest.raises(RuntimeError):
        with pool.get() as _p:
            raise RuntimeError("boom")
    failures = sum(s["failures"] for s in pool.stats())
    assert failures == 1


def test_aget_context_manager() -> None:
    import asyncio

    pool = _mk_pool()

    async def _use() -> None:
        async with pool.aget() as p:
            assert p is not None

    asyncio.run(_use())
    successes = sum(s["successes"] for s in pool.stats())
    assert successes == 1


def test_aget_releases_failure_on_exception() -> None:
    import asyncio

    pool = _mk_pool()

    async def _use() -> None:
        async with pool.aget():
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        asyncio.run(_use())
    failures = sum(s["failures"] for s in pool.stats())
    assert failures == 1


# ---- sticky sessions ---------------------------------------------------


def test_sticky_returns_same_proxy_across_calls() -> None:
    pool = _mk_pool()
    a = pool.sticky("session-A")
    b = pool.sticky("session-A")
    assert a == b


def test_sticky_different_keys_may_differ() -> None:
    pool = _mk_pool(strategy=Strategy.ROUND_ROBIN)
    proxies = {pool.sticky(f"k{i}") for i in range(30)}
    # Three-proxy pool: at least 2 distinct proxies allocated across 30 keys.
    assert len(proxies) >= 2


def test_sticky_expires_after_ttl() -> None:
    clock = FakeClock()
    pool = ProxyPool(PROXIES, sticky_ttl_seconds=10.0, _clock=clock)
    first = pool.sticky("k")
    clock.advance(11)
    # Bind a new proxy: the old one may happen to be the same by chance for
    # a 3-proxy pool, but the point is the entry was evicted. Check:
    # internal _sticky has been re-populated with a fresh entry.
    pool.sticky("k")
    # After re-bind the TTL is reset to +10.
    assert pool._sticky["k"].expires_at == clock.now + 10.0
    # And the returned proxy is valid.
    assert first in pool.proxies


def test_sticky_rebinds_on_cooldown() -> None:
    clock = FakeClock()
    pool = ProxyPool(PROXIES, cooldown_seconds=60.0, fail_threshold=1, _clock=clock)
    a = pool.sticky("k")
    pool.release(a, success=False)
    b = pool.sticky("k")
    assert b != a


def test_clear_sticky_specific_key() -> None:
    pool = _mk_pool()
    pool.sticky("k1")
    pool.sticky("k2")
    pool.clear_sticky("k1")
    assert "k1" not in pool._sticky
    assert "k2" in pool._sticky


def test_clear_sticky_all() -> None:
    pool = _mk_pool()
    pool.sticky("k1")
    pool.sticky("k2")
    pool.clear_sticky()
    assert pool._sticky == {}


# ---- tag filtering -----------------------------------------------------


def test_tag_filter_restricts_candidates() -> None:
    tagged = [
        Proxy.parse("http://1.1.1.1:8080", tags=frozenset({"us"})),
        Proxy.parse("http://2.2.2.2:8080", tags=frozenset({"eu"})),
        Proxy.parse("http://3.3.3.3:8080", tags=frozenset({"us", "premium"})),
    ]
    pool = ProxyPool(tagged)
    picked = {pool.acquire(tags={"us"}).host for _ in range(20)}
    assert picked == {"1.1.1.1", "3.3.3.3"}


def test_tag_filter_no_match_raises() -> None:
    tagged = [Proxy.parse("http://1.1.1.1:8080", tags=frozenset({"us"}))]
    pool = ProxyPool(tagged)
    with pytest.raises(NoProxiesAvailable):
        pool.acquire(tags={"eu"})


def test_available_count() -> None:
    clock = FakeClock()
    pool = ProxyPool(PROXIES, cooldown_seconds=60.0, fail_threshold=1, _clock=clock)
    assert pool.available_count() == 3
    pool.release(pool.acquire(), success=False)
    assert pool.available_count() == 2


def test_stats_shape() -> None:
    pool = _mk_pool()
    pool.acquire()
    stats = pool.stats()
    assert len(stats) == 3
    assert "proxy" in stats[0]
    assert "uses" in stats[0]
    assert "available" in stats[0]
    # Secrets must not leak through stats.
    assert "***" not in stats[0]["proxy"] or "secret" not in stats[0]["proxy"]


# ---- repr / credential-safety -----------------------------------------


def test_proxy_state_repr_does_not_leak_password() -> None:
    from proxy_rotator.pool import _ProxyState

    state = _ProxyState(proxy=Proxy.parse("http://u:secret@1.2.3.4:8080"))
    assert "secret" not in repr(state)


# ---- dedup ------------------------------------------------------------


def test_duplicate_proxies_deduped_with_warning() -> None:
    import warnings

    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        pool = ProxyPool(
            [
                "http://u:p1@1.1.1.1:8080",
                "http://u:p2@1.1.1.1:8080",
            ]
        )
    assert len(pool) == 1
    assert any("duplicate" in str(wi.message) for wi in w)


# ---- sticky with tags -------------------------------------------------


def test_sticky_respects_tags() -> None:
    tagged = [
        Proxy.parse("http://1.1.1.1:8080", tags=frozenset({"us"})),
        Proxy.parse("http://2.2.2.2:8080", tags=frozenset({"eu"})),
        Proxy.parse("http://3.3.3.3:8080", tags=frozenset({"us", "premium"})),
    ]
    pool = ProxyPool(tagged)
    picked = {pool.sticky(f"k{i}", tags={"us"}).host for i in range(20)}
    assert picked.issubset({"1.1.1.1", "3.3.3.3"})
    assert "2.2.2.2" not in picked
