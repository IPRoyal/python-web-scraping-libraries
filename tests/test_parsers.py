"""Each library's parser reads the same books from the captured pages.

The fixtures are real captures of books.toscrape.com (see fixtures/README.md).
No network or proxy needed. The Selenium and Playwright parsers run in
test_browsers.py, because they need a browser.
"""

from dataclasses import asdict

import pytest

from books_site import Book, listing_urls, parse_price, rating_from_classes
from conftest import PAGE_2_URL, PAGES, START_URL

FIRST_BOOK = Book(
    title="A Light in the Attic",
    price=51.77,
    rating=3,
    in_stock=True,
    url="http://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
)


def bs4_parse(url):
    import requests_bs4

    return requests_bs4.parse(PAGES[url], url)


def lxml_parse(url):
    import urllib3_lxml

    return urllib3_lxml.parse(PAGES[url], url)


def scrapy_parse(url):
    from scrapy.http import HtmlResponse, Request

    import scrapy_spider
    from proxy_config import GatewayProxy

    spider = scrapy_spider.BooksSpider(proxy_source=GatewayProxy("http://127.0.0.1:9"), pages=2)
    # Same Content-Type as the real site: text/html with no charset.
    response = HtmlResponse(
        url=url, body=PAGES[url], headers={"Content-Type": "text/html"}, request=Request(url)
    )
    books, next_url = [], None
    for output in spider.parse(response):
        if isinstance(output, dict):
            books.append(Book(**output))
        else:
            next_url = output.url
    return books, next_url


PARSERS = {"beautifulsoup": bs4_parse, "lxml": lxml_parse, "scrapy": scrapy_parse}


@pytest.mark.parametrize("name", PARSERS)
def test_home_page(name):
    books, next_url = PARSERS[name](START_URL)
    assert len(books) == 20
    assert books[0] == FIRST_BOOK
    assert sum(book.rating for book in books) == 57  # 4 x Five, 4 x Four, 3 x Three, 3 x Two, 6 x One
    assert all(book.in_stock for book in books)
    assert next_url == PAGE_2_URL


@pytest.mark.parametrize("name", PARSERS)
def test_page_two(name):
    books, next_url = PARSERS[name](PAGE_2_URL)
    assert len(books) == 20
    assert books[0].title == "In Her Wake"
    assert books[0].price == 12.84
    assert books[0].rating == 1
    # An HTML entity in the title attribute is decoded.
    assert books[-1].title == "You can't bury them all: Poems"
    assert next_url == "http://books.toscrape.com/catalogue/page-3.html"


@pytest.mark.parametrize("url", [START_URL, PAGE_2_URL])
def test_all_parsers_agree(url):
    results = {name: [asdict(b) for b in parse(url)[0]] for name, parse in PARSERS.items()}
    assert results["lxml"] == results["beautifulsoup"]
    assert results["scrapy"] == results["beautifulsoup"]


def test_prices_keep_the_pound_sign_decoded():
    """The pages are UTF-8 with no charset header; parsers read the <meta> tag."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(PAGES[START_URL], "html.parser")
    assert soup.select_one("p.price_color").get_text() == "£51.77"


def test_helpers():
    assert parse_price("£51.77") == 51.77
    assert parse_price("Â£12.84") == 12.84
    assert rating_from_classes(["star-rating", "Five"]) == 5
    assert rating_from_classes(["star-rating"]) == 0
    assert listing_urls(3, "https://books.toscrape.com") == [
        "https://books.toscrape.com/",
        "https://books.toscrape.com/catalogue/page-2.html",
        "https://books.toscrape.com/catalogue/page-3.html",
    ]
