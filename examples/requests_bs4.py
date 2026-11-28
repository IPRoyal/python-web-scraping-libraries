"""Requests + Beautiful Soup: download listing pages through a proxy and parse them.

Requests fetches the HTML, Beautiful Soup finds the books with CSS selectors,
and the scraper follows the "next" link from page to page.

    python examples/requests_bs4.py --pages 3
    python examples/requests_bs4.py --proxy-type datacenter
"""

import os
import sys
from typing import List, Optional, Tuple
from urllib.parse import urljoin

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import requests
from bs4 import BeautifulSoup

from books_site import Book, parse_args, parse_price, print_books, rating_from_classes, write_csv
from proxy_config import (
    ProxySource,
    describe,
    load_dotenv_if_present,
    proxy_source_from_env,
    try_proxies,
)


def fetch(url: str, proxy_url: str, timeout: float = 30) -> bytes:
    # Requests takes one proxy per URL scheme. Both point at the same proxy.
    proxies = {"http": proxy_url, "https": proxy_url}
    response = requests.get(url, proxies=proxies, timeout=timeout)
    response.raise_for_status()
    # Return bytes, not response.text: the site sends no charset in its
    # Content-Type header, so Requests would decode the page as ISO-8859-1 and
    # turn "£" into "Â£". Beautiful Soup reads the <meta> charset from the bytes.
    return response.content


def parse(html: bytes, page_url: str) -> Tuple[List[Book], Optional[str]]:
    """Return the books on one listing page and the URL of the next page."""
    soup = BeautifulSoup(html, "html.parser")
    books = []
    for pod in soup.select("article.product_pod"):
        link = pod.select_one("h3 a")
        books.append(
            Book(
                title=link["title"],
                price=parse_price(pod.select_one("p.price_color").get_text()),
                rating=rating_from_classes(pod.select_one("p.star-rating")["class"]),
                in_stock="In stock" in pod.select_one("p.availability").get_text(),
                url=urljoin(page_url, link["href"]),
            )
        )
    next_link = soup.select_one("li.next a")
    return books, urljoin(page_url, next_link["href"]) if next_link else None


def scrape(start_url: str, pages: int, source: ProxySource, backoff: float = 1.0) -> List[Book]:
    """Follow the "next" links for up to ``pages`` pages.

    Each page goes through ``source.next()``: the same gateway URL for
    residential proxies, the next IP in the list for datacenter proxies.
    """
    books: List[Book] = []
    url: Optional[str] = start_url
    for _ in range(pages):
        if url is None:
            break
        html = try_proxies(source, lambda proxy, url=url: fetch(url, proxy), backoff=backoff)
        page_books, url = parse(html, url)
        books.extend(page_books)
    return books


def main() -> None:
    args = parse_args(__doc__.splitlines()[0])
    load_dotenv_if_present()
    source = proxy_source_from_env(proxy_type=args.proxy_type)
    print("Proxy:", describe(source))
    books = scrape(args.start_url, args.pages, source)
    print(f"Scraped {len(books)} books from {args.pages} page(s):")
    print_books(books)
    if args.csv:
        write_csv(books, args.csv)
        print("Saved to", args.csv)


if __name__ == "__main__":
    main()
