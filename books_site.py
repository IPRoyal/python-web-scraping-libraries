"""What every example scrapes: the book listings on books.toscrape.com.

books.toscrape.com is a public practice site built for scraping exercises.
Each listing page has 20 books; the examples read the title, price, star
rating, stock status and link of each one.
"""

from __future__ import annotations

import argparse
import csv
import re
from dataclasses import asdict, dataclass, fields
from typing import Iterable, List, Sequence

START_URL = "https://books.toscrape.com/"

# The site writes the rating as a class name: <p class="star-rating Three">.
RATINGS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}

_PRICE_RE = re.compile(r"\d+(?:\.\d+)?")


@dataclass(frozen=True)
class Book:
    title: str
    price: float
    rating: int
    in_stock: bool
    url: str


def parse_price(text: str) -> float:
    """'£51.77' -> 51.77"""
    match = _PRICE_RE.search(text)
    if not match:
        raise ValueError(f"no price in {text!r}")
    return float(match.group())


def rating_from_classes(classes: Iterable[str]) -> int:
    """['star-rating', 'Three'] -> 3 (0 if there's no rating word)."""
    for name in classes:
        if name in RATINGS:
            return RATINGS[name]
    return 0


def listing_urls(pages: int, start_url: str = START_URL) -> List[str]:
    """URLs of the first ``pages`` listing pages: the home page, then page-2 onwards."""
    base = start_url.rstrip("/") + "/"
    return [base] + [f"{base}catalogue/page-{n}.html" for n in range(2, pages + 1)]


def parse_args(description: str, default_pages: int = 2) -> argparse.Namespace:
    """The command-line options every example shares."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--pages", type=int, default=default_pages, help="listing pages to scrape")
    parser.add_argument(
        "--proxy-type",
        choices=["residential", "datacenter"],
        help="IPRoyal proxy type (default: IPROYAL_PROXY_TYPE, else residential). "
        "PROXY_URL overrides it.",
    )
    parser.add_argument("--start-url", default=START_URL, help="first listing page")
    parser.add_argument("--csv", metavar="PATH", help="also save the books to a CSV file")
    return parser.parse_args()


def print_books(books: Sequence[Book], limit: int = 5) -> None:
    for book in books[:limit]:
        stock = "in stock" if book.in_stock else "out of stock"
        print(f"  £{book.price:>6.2f}  {book.rating}/5  {stock:<12}  {book.title}")
    if len(books) > limit:
        print(f"  ... and {len(books) - limit} more")


def write_csv(books: Sequence[Book], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=[f.name for f in fields(Book)])
        writer.writeheader()
        for book in books:
            writer.writerow(asdict(book))
