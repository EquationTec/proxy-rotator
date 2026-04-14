"""Proxy pool with rotation strategies, cooldown on failure, and sticky sessions.

Design:
- A pool owns a list of `Proxy` objects and per-proxy state (use count, fail
  streak, cooldown-until timestamp).
- `acquire` picks a healthy proxy per the configured strategy and increments
  its use count before returning it.
- `release` reports success or failure so the pool can manage cooldown.
- `sticky(key)` returns a context manager that binds a proxy to ``key`` for
  the duration of a TTL window. The same key reuses the same proxy until it
  either expires or is marked failed.
- Health checks (optional, via the `health` extra) run httpx requests against
  a configurable URL, marking unreachable proxies as in-cooldown.
"""

from __future__ import annotations

import itertools
import random
import threading
import time
import warnings
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from enum import Enum
from typing import AsyncIterator, Iterator

from proxy_rotator.proxy import Proxy


class Strategy(str, Enum):
    """Rotation strategy for picking the next proxy."""

    ROUND_ROBIN = "round_robin"
    RANDOM = "random"
    LEAST_USED = "least_used"


@dataclass
class _ProxyState:
    """Mutable per-proxy state tracked by the pool."""

    proxy: Proxy
    uses: int = 0
    successes: int = 0
    failures: int = 0
    fail_streak: int = 0
    cooldown_until: float = 0.0  # unix seconds; 0 = available now
    required_tags: frozenset[str] = field(default_factory=frozenset)

    def available(self, now: float) -> bool:
        return now >= self.cooldown_until


@dataclass
class _StickyEntry:
    proxy: Proxy
    expires_at: float


class NoProxiesAvailable(RuntimeError):
    """All proxies are in cooldown or none matched the requested tag filter."""


class ProxyPool:
    """Rotating proxy pool.

    Args:
        proxies: list of ``Proxy`` objects or proxy URL strings.
        strategy: how ``acquire`` picks the next proxy.
        cooldown_seconds: base cooldown after a failure. Doubles per
            consecutive failure up to ``max_cooldown_seconds``.
        max_cooldown_seconds: ceiling on the exponential backoff.
        fail_threshold: number of consecutive failures before a cooldown
            starts. 1 means every failure triggers cooldown.
        sticky_ttl_seconds: how long a sticky session binding stays valid
            without use. Each acquire refreshes the TTL.
        _clock: injectable time source for tests. Defaults to ``time.time``.
    """

    def __init__(
        self,
        proxies: list[Proxy | str],
        strategy: Strategy | str = Strategy.ROUND_ROBIN,
        cooldown_seconds: float = 60.0,
        max_cooldown_seconds: float = 1800.0,
        fail_threshold: int = 1,
        sticky_ttl_seconds: float = 300.0,
        _clock=time.time,
    ) -> None:
        if not proxies:
            raise ValueError("proxy pool requires at least one proxy")
        seen: set[Proxy] = set()
        states: list[_ProxyState] = []
        for p in proxies:
            proxy = p if isinstance(p, Proxy) else Proxy.parse(p)
            if proxy in seen:
                warnings.warn(
                    f"duplicate proxy endpoint {proxy} ignored (differs only in credentials?)",
                    stacklevel=2,
                )
                continue
            seen.add(proxy)
            states.append(_ProxyState(proxy=proxy, required_tags=proxy.tags))
        self._states = states
        self._strategy = Strategy(strategy)
        self._cooldown = cooldown_seconds
        self._max_cooldown = max_cooldown_seconds
        self._fail_threshold = max(1, int(fail_threshold))
        self._sticky_ttl = sticky_ttl_seconds
        self._rr_counter = itertools.count()
        self._rng = random.Random()
        self._sticky: dict[str, _StickyEntry] = {}
        self._lock = threading.Lock()
        self._clock = _clock

    # ---- inspection ------------------------------------------------------

    def __len__(self) -> int:
        return len(self._states)

    @property
    def proxies(self) -> list[Proxy]:
        return [s.proxy for s in self._states]

    def available_count(self) -> int:
        now = self._clock()
        return sum(1 for s in self._states if s.available(now))

    def stats(self) -> list[dict]:
        """Per-proxy stats snapshot. Safe to log (uses ``safe_url``)."""
        now = self._clock()
        return [
            {
                "proxy": s.proxy.safe_url,
                "uses": s.uses,
                "successes": s.successes,
                "failures": s.failures,
                "fail_streak": s.fail_streak,
                "available": s.available(now),
                "cooldown_remaining": max(0.0, s.cooldown_until - now),
            }
            for s in self._states
        ]

    # ---- acquire / release ----------------------------------------------

    def acquire(
        self,
        tags: frozenset[str] | set[str] | None = None,
    ) -> Proxy:
        """Pick and reserve a proxy according to the configured strategy.

        If ``tags`` is given, restricts to proxies whose ``tags`` include all
        the requested tags. Raises ``NoProxiesAvailable`` if no matching
        proxy is healthy.
        """
        required = frozenset(tags or ())
        with self._lock:
            now = self._clock()
            candidates = [
                s
                for s in self._states
                if s.available(now) and required.issubset(s.proxy.tags)
            ]
            if not candidates:
                raise NoProxiesAvailable(
                    f"no proxy available (tags={sorted(required)}, "
                    f"pool_size={len(self._states)})"
                )
            state = self._pick(candidates)
            state.uses += 1
            return state.proxy

    def release(self, proxy: Proxy, success: bool) -> None:
        """Report the outcome of a request made through ``proxy``."""
        with self._lock:
            state = self._state_for(proxy)
            if state is None:
                return
            if success:
                state.successes += 1
                state.fail_streak = 0
            else:
                state.failures += 1
                state.fail_streak += 1
                if state.fail_streak >= self._fail_threshold:
                    backoff = min(
                        self._max_cooldown,
                        self._cooldown * (2 ** (state.fail_streak - self._fail_threshold)),
                    )
                    state.cooldown_until = self._clock() + backoff

    @contextmanager
    def get(
        self,
        tags: frozenset[str] | set[str] | None = None,
    ) -> Iterator[Proxy]:
        """Sync context manager. Releases with success=True on clean exit,
        success=False on exception."""
        proxy = self.acquire(tags=tags)
        try:
            yield proxy
        except Exception:
            self.release(proxy, success=False)
            raise
        else:
            self.release(proxy, success=True)

    @asynccontextmanager
    async def aget(
        self,
        tags: frozenset[str] | set[str] | None = None,
    ) -> AsyncIterator[Proxy]:
        """Async equivalent of ``get``."""
        proxy = self.acquire(tags=tags)
        try:
            yield proxy
        except Exception:
            self.release(proxy, success=False)
            raise
        else:
            self.release(proxy, success=True)

    # ---- sticky sessions -------------------------------------------------

    def sticky(
        self,
        key: str,
        tags: frozenset[str] | set[str] | None = None,
    ) -> Proxy:
        """Return (and refresh TTL on) a sticky proxy for ``key``.

        Subsequent calls with the same key return the same proxy until it
        expires or is marked failed enough times to cooldown. On expiry or
        cooldown, a new proxy is bound. If ``tags`` is given, candidates are
        filtered the same way as ``acquire``.
        """
        required = frozenset(tags or ())
        with self._lock:
            now = self._clock()
            entry = self._sticky.get(key)
            if entry is not None:
                state = self._state_for(entry.proxy)
                if (
                    state is not None
                    and state.available(now)
                    and entry.expires_at > now
                    and required.issubset(state.proxy.tags)
                ):
                    entry.expires_at = now + self._sticky_ttl
                    state.uses += 1
                    return state.proxy
                del self._sticky[key]
            # Pick a fresh proxy and bind.
            candidates = [
                s
                for s in self._states
                if s.available(now) and required.issubset(s.proxy.tags)
            ]
            if not candidates:
                raise NoProxiesAvailable(
                    f"no proxy available for sticky session (pool_size={len(self._states)})"
                )
            state = self._pick(candidates)
            state.uses += 1
            self._sticky[key] = _StickyEntry(proxy=state.proxy, expires_at=now + self._sticky_ttl)
            return state.proxy

    def clear_sticky(self, key: str | None = None) -> None:
        """Drop sticky binding for ``key`` or all bindings if ``key`` is None."""
        with self._lock:
            if key is None:
                self._sticky.clear()
            else:
                self._sticky.pop(key, None)

    # ---- internals -------------------------------------------------------

    def _state_for(self, proxy: Proxy) -> _ProxyState | None:
        for s in self._states:
            if s.proxy == proxy:
                return s
        return None

    def _pick(self, candidates: list[_ProxyState]) -> _ProxyState:
        if self._strategy is Strategy.RANDOM:
            return self._rng.choice(candidates)
        if self._strategy is Strategy.LEAST_USED:
            return min(candidates, key=lambda s: s.uses)
        # ROUND_ROBIN over current candidates by pool order.
        idx = next(self._rr_counter) % len(candidates)
        return candidates[idx]
