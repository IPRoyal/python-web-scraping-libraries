import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "examples"))
sys.path.insert(0, TESTS)

from mock_proxy import MockProxy  # noqa: E402

FIXTURES = os.path.join(TESTS, "fixtures")

# Plain HTTP, so clients send the request to the proxy as-is instead of opening
# a CONNECT tunnel. The mock proxy answers with the captured pages.
START_URL = "http://books.toscrape.com/"
PAGE_2_URL = "http://books.toscrape.com/catalogue/page-2.html"

USERNAME = "user123"
PASSWORD = "pass321_country-us_session-ab12cd34_lifetime-10m"


def read_fixture(name: str) -> bytes:
    with open(os.path.join(FIXTURES, name), "rb") as handle:
        return handle.read()


PAGES = {
    START_URL: read_fixture("books_index.html"),
    PAGE_2_URL: read_fixture("books_page_2.html"),
}


@pytest.fixture
def mock_proxy():
    with MockProxy(PAGES) as proxy:
        yield proxy


@pytest.fixture
def proxy_url(mock_proxy):
    return mock_proxy.url(USERNAME, PASSWORD)
