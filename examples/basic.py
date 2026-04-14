"""Minimal example: rotate proxies, report outcomes, inspect stats.

Run:
    python -m examples.basic
"""

from __future__ import annotations

from proxy_rotator import ProxyPool, Strategy


def main() -> None:
    pool = ProxyPool(
        [
            "http://1.2.3.4:8080",
            "http://5.6.7.8:8080",
            "socks5://9.10.11.12:1080",
        ],
        strategy=Strategy.ROUND_ROBIN,
        cooldown_seconds=30.0,
    )

    for i in range(6):
        with pool.get() as proxy:
            print(f"request {i}: using {proxy}")
            # Simulate a failure on the second proxy every other request.
            if i % 2 == 0 and proxy.host == "5.6.7.8":
                raise RuntimeError("simulated network error")

    print("\nPool stats:")
    for s in pool.stats():
        print(
            f"  {s['proxy']:<40} uses={s['uses']} "
            f"success={s['successes']} fail={s['failures']} "
            f"available={s['available']}"
        )


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        print(f"request failed: {e}")
