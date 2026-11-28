"""Selenium and Playwright scrape through the mock proxy in a real headless browser.

Each test needs its browser: Chrome for Selenium (Selenium Manager fetches
ChromeDriver), and Chromium for Playwright (``playwright install chromium``).
If a browser can't start, the test is skipped, unless REQUIRE_BROWSERS=1 is
set, as it is in CI, where a missing browser fails the run.
"""

import os
from dataclasses import asdict

import pytest

from conftest import PAGE_2_URL, PAGES, PASSWORD, START_URL, USERNAME

# Test-only: desktop Chrome tries https:// first for http:// links and stops at
# a warning page when that fails. The mock proxy can't serve HTTPS, so the
# Selenium test turns that off. Real scraping uses https:// URLs anyway.
CHROME_HTTP_ONLY = (
    "--disable-features=HttpsUpgrades,HttpsFirstBalancedModeAutoEnable,"
    "HttpsFirstModeV2ForTypicallySecureUsers"
)


REQUIRED = os.environ.get("REQUIRE_BROWSERS") == "1"


def browser_unavailable(exc: Exception):
    if REQUIRED:
        raise exc
    pytest.skip(f"browser not available: {exc.__class__.__name__}: {str(exc).splitlines()[0]}")


def need(module: str) -> None:
    """Skip if the library isn't installed (requirements-browsers.txt), unless required."""
    if not REQUIRED:
        pytest.importorskip(module)


def expected_books():
    import requests_bs4

    books = []
    for url in (START_URL, PAGE_2_URL):
        books.extend(requests_bs4.parse(PAGES[url], url)[0])
    return [asdict(b) for b in books]


def check_proxy_saw_credentials(mock_proxy):
    page_requests = [r for r in mock_proxy.seen if r["url"] in PAGES]
    assert [r["url"] for r in page_requests] == [START_URL, PAGE_2_URL]
    for record in page_requests:
        assert record["username"] == USERNAME
        assert record["password"] == PASSWORD


def test_playwright(mock_proxy, proxy_url):
    need("playwright")
    import playwright_example
    from playwright.sync_api import Error

    try:
        books = playwright_example.scrape(START_URL, 2, proxy_url)
    except Error as exc:
        if "Executable doesn't exist" in str(exc):
            browser_unavailable(exc)
        raise
    assert [asdict(b) for b in books] == expected_books()
    # The browser first asked without credentials, got the 407, then sent them.
    assert mock_proxy.challenges >= 1
    check_proxy_saw_credentials(mock_proxy)


def test_selenium_through_the_relay(mock_proxy, proxy_url):
    need("selenium")
    import selenium_example
    from selenium.common.exceptions import NoSuchDriverException, SessionNotCreatedException

    try:
        books = selenium_example.scrape(START_URL, 2, proxy_url, extra_arguments=[CHROME_HTTP_ONLY])
    except (NoSuchDriverException, SessionNotCreatedException) as exc:
        browser_unavailable(exc)
    assert [asdict(b) for b in books] == expected_books()
    # The relay adds the credentials, so the proxy never had to ask.
    assert mock_proxy.challenges == 0
    check_proxy_saw_credentials(mock_proxy)


def test_playwright_proxy_dict():
    need("playwright")
    from playwright_example import playwright_proxy

    assert playwright_proxy("http://user:pass_country-us@geo.iproyal.com:12321") == {
        "server": "http://geo.iproyal.com:12321",
        "username": "user",
        "password": "pass_country-us",
    }
    assert playwright_proxy("http://45.12.106.20:12323") == {"server": "http://45.12.106.20:12323"}
