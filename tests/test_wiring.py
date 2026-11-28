"""Each HTTP library scrapes through the proxy with the right credentials.

Runs against the local mock proxy, which serves the captured pages, so no
network access or proxy account is needed.
"""

import asyncio
import json
import os
import subprocess
import sys

import pytest
import requests
import urllib3

from conftest import PAGE_2_URL, PAGES, PASSWORD, ROOT, START_URL, USERNAME
from mock_proxy import MockProxy
from proxy_config import DatacenterRotator, GatewayProxy


def check_seen(mock_proxy, urls):
    page_requests = [r for r in mock_proxy.seen if r["url"] in PAGES]
    assert [r["url"] for r in page_requests] == urls
    for record in page_requests:
        assert record["username"] == USERNAME
        assert record["password"] == PASSWORD


def test_requests_bs4(mock_proxy, proxy_url):
    import requests_bs4

    books = requests_bs4.scrape(START_URL, 2, GatewayProxy(proxy_url), backoff=0)
    assert len(books) == 40
    check_seen(mock_proxy, [START_URL, PAGE_2_URL])


def test_requests_text_would_garble_the_pound_sign(mock_proxy, proxy_url):
    """Why the examples parse response.content: the site sends no charset."""
    response = requests.get(START_URL, proxies={"http": proxy_url}, timeout=10)
    assert response.encoding == "ISO-8859-1"
    assert "Â£51.77" in response.text
    assert "£51.77" in response.content.decode("utf-8")


def test_urllib3_lxml(mock_proxy, proxy_url):
    import urllib3_lxml

    books = urllib3_lxml.scrape(START_URL, 2, GatewayProxy(proxy_url), backoff=0)
    assert len(books) == 40
    check_seen(mock_proxy, [START_URL, PAGE_2_URL])


def test_urllib3_ignores_credentials_in_the_proxy_url(mock_proxy, proxy_url):
    """Why urllib3_lxml.fetch sends them in a header instead."""
    with urllib3.ProxyManager(proxy_url) as manager:
        response = manager.request("GET", START_URL, retries=False)
    assert response.status == 407


def test_aiohttp_concurrent(mock_proxy, proxy_url):
    import aiohttp_concurrent

    books = asyncio.run(aiohttp_concurrent.scrape([START_URL, PAGE_2_URL], GatewayProxy(proxy_url), backoff=0))
    assert len(books) == 40
    assert books[0].title == "A Light in the Attic"
    assert books[20].title == "In Her Wake"  # gather keeps the URL order
    # Concurrent, so the two requests can reach the proxy in either order.
    assert sorted(mock_proxy.urls_seen()) == sorted([START_URL, PAGE_2_URL])
    assert all(r["username"] == USERNAME and r["password"] == PASSWORD for r in mock_proxy.seen)


def test_scrapy_spider(mock_proxy, proxy_url, tmp_path):
    """Runs the example as a script with PROXY_URL set (Scrapy's reactor can't restart in-process)."""
    output = tmp_path / "books.json"
    env = dict(os.environ, PROXY_URL=proxy_url)
    result = subprocess.run(
        [sys.executable, os.path.join(ROOT, "examples", "scrapy_spider.py"),
         "--pages", "2", "--start-url", START_URL, "--output", str(output)],
        env=env, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    books = json.loads(output.read_text(encoding="utf-8"))
    assert len(books) == 40
    assert {"title": "A Light in the Attic", "price": 51.77, "rating": 3, "in_stock": True,
            "url": "http://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html"} in books
    # robots.txt goes through the proxy too, so nothing leaves without it.
    assert "http://books.toscrape.com/robots.txt" in mock_proxy.urls_seen()
    assert all(r["username"] == USERNAME and r["password"] == PASSWORD for r in mock_proxy.seen)
    check_seen(mock_proxy, [START_URL, PAGE_2_URL])


def test_no_credentials_gets_407():
    import requests_bs4

    with MockProxy(PAGES) as proxy:
        with pytest.raises(requests.HTTPError, match="407"):
            requests_bs4.fetch(START_URL, proxy.url())
        assert proxy.challenges == 1


def test_datacenter_list_spreads_pages_across_ips():
    import requests_bs4

    with MockProxy(PAGES) as first, MockProxy(PAGES) as second:
        rotator = DatacenterRotator([first.url("dc1", "pw1"), second.url("dc2", "pw2")])
        books = requests_bs4.scrape(START_URL, 2, rotator, backoff=0)
        assert len(books) == 40
        assert first.urls_seen() == [START_URL]
        assert second.urls_seen() == [PAGE_2_URL]
        assert first.seen[0]["username"] == "dc1" and second.seen[0]["password"] == "pw2"


@pytest.mark.parametrize("module", ["requests_bs4", "urllib3_lxml"])
def test_failing_datacenter_ip_is_skipped_and_dropped(module):
    scraper = __import__(module)
    with MockProxy(PAGES, fail_with=502) as broken, MockProxy(PAGES) as working:
        rotator = DatacenterRotator(
            [broken.url("dc1", "pw1"), working.url("dc2", "pw2")], max_failures=1
        )
        books = scraper.scrape(START_URL, 2, rotator, backoff=0)
        assert len(books) == 40
        assert rotator.dropped == [broken.url("dc1", "pw1")]
        assert working.urls_seen() == [START_URL, PAGE_2_URL]


def test_aiohttp_moves_to_the_next_ip():
    import aiohttp_concurrent

    with MockProxy(PAGES, fail_with=502) as broken, MockProxy(PAGES) as working:
        rotator = DatacenterRotator([broken.url("a", "b"), working.url("c", "d")], max_failures=1)
        books = asyncio.run(aiohttp_concurrent.scrape([START_URL], rotator, backoff=0))
        assert len(books) == 20
        assert rotator.active == [working.url("c", "d")]


def test_datacenter_rotation_example():
    import datacenter_rotation

    with MockProxy(PAGES, fail_with=403) as broken, MockProxy(PAGES) as working:
        rotator = DatacenterRotator([broken.url("a", "b"), working.url("c", "d")], max_failures=2)
        pages = list(datacenter_rotation.scrape_with_rotation(START_URL, 2, rotator))
        assert [(number, len(books)) for number, _proxy, books in pages] == [(1, 20), (2, 20)]
        assert {proxy for _n, proxy, _b in pages} == {working.url("c", "d")}
        # One failure on page 1 and another on page 2: dropped after the second.
        assert rotator.dropped == [broken.url("a", "b")]
