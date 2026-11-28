"""Scrapy: a spider that crawls the listing pages through a proxy.

A small downloader middleware sets ``request.meta["proxy"]`` on every request,
retries included, from the same proxy source the other examples use. Scrapy's
built-in HttpProxyMiddleware then reads the credentials from that URL and
sends them in a Proxy-Authorization header.

    python examples/scrapy_spider.py --pages 3 --output books.json

Runs as a plain script (no Scrapy project needed) through CrawlerProcess.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import scrapy
from scrapy.crawler import CrawlerProcess

from books_site import START_URL, parse_price, rating_from_classes
from proxy_config import ProxySource, describe, load_dotenv_if_present, proxy_source_from_env

# Responses that count against a proxy: missing or wrong credentials, refused,
# rate limited, or a proxy-side error.
FAILURE_STATUSES = {403, 407, 429, 502, 503}


class ProxySourceMiddleware:
    """Give each request the next proxy from the spider's proxy source."""

    def __init__(self, crawler):
        self.crawler = crawler

    @classmethod
    def from_crawler(cls, crawler):
        return cls(crawler)

    @property
    def source(self) -> ProxySource:
        return self.crawler.spider.proxy_source

    # spider=None keeps this working on Scrapy versions that still pass it.
    def process_request(self, request, spider=None):
        request.meta["proxy"] = self.source.next()
        return None

    def process_response(self, request, response, spider=None):
        proxy = request.meta.get("proxy")
        if response.status in FAILURE_STATUSES:
            self.source.report_failure(proxy)
        else:
            self.source.report_success(proxy)
        return response

    def process_exception(self, request, exception, spider=None):
        self.source.report_failure(request.meta.get("proxy"))
        return None


class BooksSpider(scrapy.Spider):
    name = "books"
    custom_settings = {
        "ROBOTSTXT_OBEY": True,
        "DOWNLOAD_DELAY": 0.5,
        "RETRY_HTTP_CODES": [429, 500, 502, 503, 504, 407, 403],
        "DOWNLOADER_MIDDLEWARES": {
            # Before HttpProxyMiddleware (750), so it sees the proxy URL.
            ProxySourceMiddleware: 100,
        },
    }

    def __init__(self, proxy_source: ProxySource, pages: int = 2, start_url: str = START_URL, **kwargs):
        super().__init__(**kwargs)
        self.proxy_source = proxy_source
        self.max_pages = pages
        self.start_urls = [start_url]
        self.pages_seen = 0

    def parse(self, response):
        self.pages_seen += 1
        for pod in response.css("article.product_pod"):
            yield {
                "title": pod.css("h3 a::attr(title)").get(),
                "price": parse_price(pod.css("p.price_color::text").get()),
                "rating": rating_from_classes(pod.css("p.star-rating::attr(class)").get().split()),
                "in_stock": "In stock" in " ".join(pod.css("p.availability::text").getall()),
                "url": response.urljoin(pod.css("h3 a::attr(href)").get()),
            }
        next_href = response.css("li.next a::attr(href)").get()
        if next_href and self.pages_seen < self.max_pages:
            yield response.follow(next_href, callback=self.parse)


def run(source: ProxySource, pages: int, output: str, start_url: str = START_URL, settings=None) -> None:
    """Run the spider and write the books to ``output`` (JSON)."""
    # Older Scrapy versions append to an existing feed file, which would break
    # the JSON, and don't know FEED_MODE. Removing the file works on both.
    if os.path.exists(output):
        os.remove(output)
    process = CrawlerProcess(
        settings={
            "LOG_LEVEL": "WARNING",
            "MEMUSAGE_ENABLED": False,  # needs an extra package on Windows
            "FEED_MODE": "overwrite",
            "FEEDS": {output: {"format": "json", "encoding": "utf8"}},
            **(settings or {}),
        }
    )
    process.crawl(BooksSpider, proxy_source=source, pages=pages, start_url=start_url)
    process.start()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pages", type=int, default=2)
    parser.add_argument("--proxy-type", choices=["residential", "datacenter"])
    parser.add_argument("--start-url", default=START_URL)
    parser.add_argument("--output", default="books.json", help="JSON file for the scraped books")
    args = parser.parse_args()

    load_dotenv_if_present()
    source = proxy_source_from_env(proxy_type=args.proxy_type)
    print("Proxy:", describe(source))
    run(source, args.pages, args.output, args.start_url)
    print("Saved to", args.output)


if __name__ == "__main__":
    main()
