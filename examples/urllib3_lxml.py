"""urllib3 + lxml: the same scrape with a lower-level client and XPath.

urllib3 doesn't read credentials from the proxy URL, so they go in a
Proxy-Authorization header. lxml parses the page and XPath picks the fields.

    python examples/urllib3_lxml.py --pages 3
"""

import os
import sys
from typing import List, Optional, Tuple
from urllib.parse import urljoin

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import lxml.html
import urllib3

from books_site import Book, parse_args, parse_price, print_books, rating_from_classes, write_csv
from proxy_config import (
    ProxySource,
    describe,
    load_dotenv_if_present,
    proxy_source_from_env,
    split_proxy_url,
    try_proxies,
)


def fetch(url: str, proxy_url: str, timeout: float = 30) -> bytes:
    server, username, password = split_proxy_url(proxy_url)
    headers = None
    if username is not None:
        headers = urllib3.make_headers(proxy_basic_auth=f"{username}:{password}")
    with urllib3.ProxyManager(server, proxy_headers=headers) as manager:
        response = manager.request("GET", url, timeout=timeout, retries=False)
    if response.status >= 400:
        raise urllib3.exceptions.HTTPError(f"HTTP {response.status} for {url}")
    return response.data


def parse(html: bytes, page_url: str) -> Tuple[List[Book], Optional[str]]:
    """Return the books on one listing page and the URL of the next page."""
    # Pass bytes: lxml then reads the charset from the page's <meta> tag.
    doc = lxml.html.fromstring(html)
    books = []
    for pod in doc.xpath('//article[@class="product_pod"]'):
        link = pod.xpath(".//h3/a")[0]
        rating = pod.xpath('string(.//p[contains(@class, "star-rating")]/@class)')
        availability = pod.xpath('normalize-space(.//p[contains(@class, "availability")])')
        books.append(
            Book(
                title=link.get("title"),
                price=parse_price(pod.xpath('string(.//p[@class="price_color"])')),
                rating=rating_from_classes(rating.split()),
                in_stock="In stock" in availability,
                url=urljoin(page_url, link.get("href")),
            )
        )
    next_href = doc.xpath('//li[@class="next"]/a/@href')
    return books, urljoin(page_url, next_href[0]) if next_href else None


def scrape(start_url: str, pages: int, source: ProxySource, backoff: float = 1.0) -> List[Book]:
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
