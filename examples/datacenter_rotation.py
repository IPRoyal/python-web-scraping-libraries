"""Rotate across a list of IPRoyal datacenter proxies in your own code.

Datacenter proxies are bought per IP, and each IP has its own host and port.
There's no gateway that rotates for you, so this example cycles through the
list (round robin or random), moves to the next IP when a request fails, and
drops an IP after three failures in a row.

    # .env: IPROYAL_DATACENTER_PROXIES=45.12.106.20:12323:user:pass,45.12.106.21:12323:user:pass
    python examples/datacenter_rotation.py --pages 5
    python examples/datacenter_rotation.py --strategy random

Uses Requests + Beautiful Soup from requests_bs4.py for each page.
"""

import argparse
import os
import sys
from urllib.parse import urlsplit

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from books_site import START_URL, print_books
from proxy_config import DatacenterRotator, datacenter_proxies_from_env, load_dotenv_if_present
from requests_bs4 import fetch, parse


def host_port(proxy_url: str) -> str:
    parts = urlsplit(proxy_url)
    return f"{parts.hostname}:{parts.port}"


def scrape_with_rotation(start_url: str, pages: int, rotator: DatacenterRotator, attempts: int = 3):
    """Yield (page number, proxy used, books) for each page."""
    url = start_url
    for number in range(1, pages + 1):
        if url is None:
            return
        for attempt in range(1, attempts + 1):
            proxy = rotator.next()
            try:
                html = fetch(url, proxy)
            except Exception as exc:  # connection error, 407, 403, 429 ...
                rotator.report_failure(proxy)
                print(f"page {number}: {host_port(proxy)} failed ({exc.__class__.__name__}), trying the next IP")
                if attempt == attempts:
                    raise
                continue
            rotator.report_success(proxy)
            books, url = parse(html, url)
            yield number, proxy, books
            break


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pages", type=int, default=5)
    parser.add_argument("--strategy", choices=DatacenterRotator.STRATEGIES, default="round_robin")
    parser.add_argument("--start-url", default=START_URL)
    args = parser.parse_args()

    load_dotenv_if_present()
    rotator = DatacenterRotator(datacenter_proxies_from_env(), strategy=args.strategy)
    print(f"{len(rotator.active)} datacenter proxies, {args.strategy.replace('_', ' ')}")
    all_books = []
    for number, proxy, books in scrape_with_rotation(args.start_url, args.pages, rotator):
        print(f"page {number}: {len(books)} books via {host_port(proxy)}")
        all_books.extend(books)
    if rotator.dropped:
        print("Dropped after repeated failures:", ", ".join(host_port(p) for p in rotator.dropped))
    print(f"Scraped {len(all_books)} books:")
    print_books(all_books)


if __name__ == "__main__":
    main()
