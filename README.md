# proxy-rotator

[![CI](https://github.com/EquationTec/proxy-rotator/actions/workflows/ci.yml/badge.svg)](https://github.com/EquationTec/proxy-rotator/actions/workflows/ci.yml)

Async-first HTTP / SOCKS5 proxy pool. Health checks, exponential-backoff
cooldown on failure, sticky sessions, tag filtering. Integration helpers
for Playwright, httpx, and requests.

No heavyweight runtime dependencies. The only optional dep is `httpx`,
for the built-in health-check probe.

## Features

- **Rotation strategies**: round-robin, random, least-used
- **Cooldown on failure** with exponential backoff (`cooldown * 2^n`
  bounded at `max_cooldown_seconds`)
- **Sticky sessions**: bind a proxy to a session key with a TTL; same key
  reuses the same proxy until it expires or fails out
- **Tag filtering**: route requests to subsets of the pool
  (`tags={"us", "premium"}`)
- **Health checks** via httpx probe, or a custom async probe for tests
- **Credential-safe logging**: `Proxy.safe_url` and `pool.stats()` redact
  passwords
- **Integration helpers**: drop-in kwargs for Playwright, httpx, requests

## Install

```bash
pip install proxy-rotator

# optional: health-check support
pip install proxy-rotator[health]

# dev
pip install proxy-rotator[dev]
```

## Quick start

```python
from proxy_rotator import ProxyPool, Strategy

pool = ProxyPool(
    [
        "http://user:pw@1.2.3.4:8080",
        "socks5://5.6.7.8:1080",
    ],
    strategy=Strategy.ROUND_ROBIN,
    cooldown_seconds=60.0,
)

# Synchronous context manager: reports success on clean exit,
# failure on exception.
with pool.get() as proxy:
    ...  # use proxy.url with your HTTP client
```

### Async

```python
async with pool.aget() as proxy:
    ...
```

### Sticky sessions

```python
# Same key returns the same proxy for the TTL window (default 5 min).
proxy = pool.sticky("session-abc")
# Refreshes TTL on each call; rebinds if the proxy failed out.
```

### Tag filtering

```python
from proxy_rotator import Proxy, ProxyPool

pool = ProxyPool([
    Proxy.parse("http://us-1:8080", tags=frozenset({"us"})),
    Proxy.parse("http://eu-1:8080", tags=frozenset({"eu"})),
])

with pool.get(tags={"us"}) as p:
    ...  # only US-tagged proxies considered
```

### Health checks

```python
import asyncio
from proxy_rotator.health import check_pool

results = asyncio.run(check_pool(pool, url="https://httpbin.org/ip"))
# Failed proxies are automatically placed in cooldown via pool.release().
```

### Integrations

```python
from proxy_rotator import (
    httpx_proxy_kwargs,
    playwright_proxy_kwargs,
    requests_proxies_dict,
)

# httpx
async with httpx.AsyncClient(**httpx_proxy_kwargs(proxy)) as client: ...

# requests
r = requests.get(url, proxies=requests_proxies_dict(proxy), timeout=10)

# Playwright (pass to launch or new_context; creds go in dedicated fields,
# not embedded in the URL)
context = await browser.new_context(**playwright_proxy_kwargs(proxy))
```

## Design notes

- **No background tasks.** Health checks are driven by the caller
  (`await check_pool(pool)`), so the pool is easy to compose with any
  async scheduler and trivially unit-testable.
- **Injectable clock.** `ProxyPool(_clock=fake_clock)` makes
  cooldown-behavior tests deterministic.
- **Equality ignores credentials.** Rotating a proxy password does not
  detach it from its cooldown/stats state. `hash(proxy)` only depends on
  `(scheme, host, port)`.
- **Stats never leak secrets.** `pool.stats()` uses `safe_url` so you can
  log the raw output without redacting.
- **Injectable probe.** `check_pool(pool, probe=my_probe)` lets tests and
  custom probe implementations bypass httpx entirely.

## What it is not

- Not a proxy scraper or source of proxies. Bring your own list.
- Not a rotating-residential-IP provider. Targets BYO residential /
  datacenter / SOCKS5 endpoints.
- Not a full HTTP client. It produces kwargs for clients you already use.

## Tests

```bash
pip install -e '.[dev]'
pytest -v
```

46 unit tests, no network required. Covers URL parsing, all rotation
strategies, cooldown backoff math, sticky session TTL and re-binding,
tag filtering, integration kwargs shapes, credential redaction, and
health-check orchestration against a mock probe.

## Roadmap

- [x] Round-robin / random / least-used strategies
- [x] Exponential-backoff cooldown on failure
- [x] Sticky sessions with TTL
- [x] Tag filtering
- [x] Health checks with injectable probe
- [x] Playwright / httpx / requests integrations
- [ ] Metrics export (Prometheus, OTLP)
- [ ] Latency-weighted selection (least-latency strategy)
- [ ] Background health-check task helper (for callers that want it)
- [ ] Load proxies from file / env with format sniffing

## License

MIT. See [LICENSE](LICENSE).

## Use

Authorized scraping, testing your own infrastructure, research, and
anywhere a rotating proxy pool is appropriate. ToS and local law are
your problem.
