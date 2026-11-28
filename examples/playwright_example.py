"""Playwright: scrape the listing pages in headless Chromium through a proxy.

Playwright takes the proxy server, username and password as separate fields
and answers the proxy's credential challenge itself. Locators read the fields.

    playwright install chromium     # once, downloads the browser
    python examples/playwright_example.py --pages 2
"""

import os
import sys
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from playwright.sync_api import Page, sync_playwright

from books_site import Book, parse_args, parse_price, print_books, rating_from_classes, write_csv
from proxy_config import describe, load_dotenv_if_present, proxy_source_from_env, split_proxy_url


def playwright_proxy(proxy_url: str) -> Dict[str, str]:
    """http://user:pass@host:port -> {"server": ..., "username": ..., "password": ...}"""
    server, username, password = split_proxy_url(proxy_url)
    proxy = {"server": server}
    if username is not None:
        proxy["username"] = username
        proxy["password"] = password or ""
    return proxy


def parse(page: Page) -> Tuple[List[Book], Optional[str]]:
    """Read the books from the page the browser has open."""
    books = []
    for pod in page.locator("article.product_pod").all():
        link = pod.locator("h3 a")
        books.append(
            Book(
                title=link.get_attribute("title"),
                price=parse_price(pod.locator("p.price_color").inner_text()),
                rating=rating_from_classes(pod.locator("p.star-rating").get_attribute("class").split()),
                in_stock="In stock" in pod.locator("p.availability").inner_text(),
                url=urljoin(page.url, link.get_attribute("href")),
            )
        )
    next_link = page.locator("li.next a")
    next_url = urljoin(page.url, next_link.get_attribute("href")) if next_link.count() else None
    return books, next_url


def scrape(start_url: str, pages: int, proxy_url: str, headless: bool = True) -> List[Book]:
    books: List[Book] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless, proxy=playwright_proxy(proxy_url))
        try:
            page = browser.new_page()
            url: Optional[str] = start_url
            for _ in range(pages):
                if url is None:
                    break
                page.goto(url)
                page_books, url = parse(page)
                books.extend(page_books)
        finally:
            browser.close()
    return books


def main() -> None:
    args = parse_args(__doc__.splitlines()[0])
    load_dotenv_if_present()
    source = proxy_source_from_env(proxy_type=args.proxy_type)
    print("Proxy:", describe(source))
    # One browser, one proxy: a datacenter list gives the next IP in the list.
    books = scrape(args.start_url, args.pages, source.next())
    print(f"Scraped {len(books)} books from {args.pages} page(s):")
    print_books(books)
    if args.csv:
        write_csv(books, args.csv)
        print("Saved to", args.csv)


if __name__ == "__main__":
    main()
