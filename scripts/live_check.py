"""Live check through IPRoyal proxies.

Run it before publishing and after any change:

    python scripts/live_check.py              # HTTP libraries
    python scripts/live_check.py --browsers   # plus Selenium and Playwright

Residential needs IPROYAL_USERNAME and IPROYAL_PASSWORD (a sub-user with a
small traffic cap is enough). Datacenter runs too when
IPROYAL_DATACENTER_PROXIES is set. PROXY_URL is ignored. It makes about 20
small requests to books.toscrape.com and ipv4.icanhazip.com. Exits with 1 if
any check fails.
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "examples"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import aiohttp_concurrent  # noqa: E402
import compare_proxy_types  # noqa: E402
import requests_bs4  # noqa: E402
import urllib3_lxml  # noqa: E402
from books_site import START_URL, listing_urls  # noqa: E402
from proxy_config import (  # noqa: E402
    DatacenterRotator,
    GatewayProxy,
    ProxyConfigError,
    datacenter_proxies_from_env,
    load_dotenv_if_present,
    proxy_url_from_env,
)

IP_URL = "https://ipv4.icanhazip.com"


def exit_ip(proxy_url: str) -> str:
    return requests_bs4.fetch(IP_URL, proxy_url).decode().strip()


def run_scrapy(proxy_url: str) -> int:
    with tempfile.TemporaryDirectory() as folder:
        output = os.path.join(folder, "books.json")
        env = dict(os.environ, PROXY_URL=proxy_url)
        subprocess.run(
            [sys.executable, os.path.join(ROOT, "examples", "scrapy_spider.py"), "--pages", "1", "--output", output],
            env=env, check=True, timeout=180,
        )
        with open(output, encoding="utf-8") as handle:
            return len(json.load(handle))


def main() -> int:
    parser = argparse.ArgumentParser(description="Live check through IPRoyal proxies")
    parser.add_argument("--browsers", action="store_true", help="also run Selenium and Playwright")
    args = parser.parse_args()

    load_dotenv_if_present()
    env = dict(os.environ)
    env.pop("PROXY_URL", None)
    failures = []

    def check(name, call, expected):
        try:
            got = call()
        except Exception as exc:  # report every check, then fail
            failures.append(f"{name}: {exc}")
            print(f"{name}: FAILED {exc}")
            return
        status = "ok" if got == expected else "FAILED"
        print(f"{name}: {got} ({status})")
        if got != expected:
            failures.append(f"{name}: got {got}, expected {expected}")

    residential = proxy_url_from_env(env, session=None)
    gateway = GatewayProxy(residential)
    print("residential exit IP:", exit_ip(residential))
    check("requests + bs4, 1 page", lambda: len(requests_bs4.scrape(START_URL, 1, gateway)), 20)
    check("urllib3 + lxml, 1 page", lambda: len(urllib3_lxml.scrape(START_URL, 1, gateway)), 20)
    check(
        "aiohttp, 2 pages at once",
        lambda: len(asyncio.run(aiohttp_concurrent.scrape(listing_urls(2), gateway))),
        40,
    )
    check("scrapy, 1 page", lambda: run_scrapy(residential), 20)
    if args.browsers:
        import playwright_example
        import selenium_example

        check("playwright, 1 page", lambda: len(playwright_example.scrape(START_URL, 1, residential)), 20)
        check("selenium, 1 page", lambda: len(selenium_example.scrape(START_URL, 1, residential)), 20)

    try:
        datacenter = datacenter_proxies_from_env(env)
    except ProxyConfigError:
        datacenter = []
        print("datacenter: skipped (IPROYAL_DATACENTER_PROXIES not set)")
    if datacenter:
        rotator = DatacenterRotator(datacenter)
        sample = datacenter[:3]
        ips = [exit_ip(proxy) for proxy in sample]
        print("datacenter exit IPs, first", len(sample), "proxies:", ", ".join(ips))
        if len(set(ips)) != len(sample):
            failures.append("datacenter proxies in the list returned the same exit IP")
        check("requests + bs4 via datacenter list, 2 pages", lambda: len(requests_bs4.scrape(START_URL, 2, rotator)), 40)

        print("\ncompare_proxy_types.py, 2 pages:")
        sources = {"datacenter": DatacenterRotator(datacenter), "residential": GatewayProxy(residential)}
        results = compare_proxy_types.run_comparison(listing_urls(2), sources, expect="product_pod")
        print(compare_proxy_types.format_table(compare_proxy_types.summarize(results)))

    if failures:
        print("\nFAILED:\n- " + "\n- ".join(failures))
        return 1
    print("\nAll live checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
