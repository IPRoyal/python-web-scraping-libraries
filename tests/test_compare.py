"""The comparison script's maths on canned results, and one measurement through the mock proxy."""

import os
import sys

import pytest

from conftest import PAGES, ROOT, START_URL
from mock_proxy import MockProxy
from proxy_config import DatacenterRotator, GatewayProxy

sys.path.insert(0, os.path.join(ROOT, "scripts"))

import compare_proxy_types as compare  # noqa: E402
from compare_proxy_types import Result  # noqa: E402

CANNED = [
    Result("datacenter", "u1", True, 200, 0.20, 1000),
    Result("residential", "u1", True, 200, 1.00, 1500),
    Result("datacenter", "u2", True, 200, 0.40, 1000),
    Result("residential", "u2", True, 200, 2.00, 2500),
    Result("datacenter", "u3", True, 200, 0.30, 1000),
    Result("datacenter", "u4", False, 429, 5.00, 200, "HTTP 429"),
]


def test_summary_per_type_in_first_seen_order():
    datacenter, residential = compare.summarize(CANNED)
    assert datacenter.proxy_type == "datacenter"
    assert datacenter.requests == 4
    assert datacenter.successes == 3
    assert datacenter.success_rate == 0.75
    # Median of the successful times only: 0.2, 0.3, 0.4. The 5 s failure is left out.
    assert datacenter.median_seconds == pytest.approx(0.30)
    # Bytes count failed responses too.
    assert datacenter.total_bytes == 3200
    assert datacenter.bytes_per_request == 800

    assert residential.requests == 2
    assert residential.success_rate == 1.0
    assert residential.median_seconds == pytest.approx(1.5)  # even count: mean of the middle two
    assert residential.total_bytes == 4000
    assert residential.bytes_per_request == 2000


def test_all_failed_has_no_median():
    (summary,) = compare.summarize([Result("datacenter", "u", False, None, 30.0, 0, "ConnectTimeout")])
    assert summary.success_rate == 0
    assert summary.median_seconds is None
    assert "n/a" in compare.format_table([summary])


def test_table_layout():
    table = compare.format_table(compare.summarize(CANNED)).splitlines()
    assert table[0].split() == ["proxy", "type", "requests", "success", "median", "time", "bytes", "total", "KB/request"]
    assert table[2].split() == ["datacenter", "4", "75%", "0.30", "s", "3,200", "0.8"]
    assert table[3].split() == ["residential", "2", "100%", "1.50", "s", "4,000", "2.0"]


def test_run_alternates_types_and_reports_outcomes(capsys):
    calls = []

    def fake_measure(url, proxy, proxy_type, expect, timeout):
        calls.append((url, proxy_type, proxy))
        ok = proxy != "http://dc-bad:1"
        return Result(proxy_type, url, ok, 200 if ok else 403, 0.1, 100, "" if ok else "HTTP 403")

    rotator = DatacenterRotator(["http://dc-bad:1", "http://dc-good:1"], max_failures=1)
    sources = {"datacenter": rotator, "residential": GatewayProxy("http://res:1")}
    results = compare.run_comparison(["a", "b"], sources, pause=0, measure_fn=fake_measure)
    assert [(u, t) for u, t, _p in calls] == [
        ("a", "datacenter"), ("a", "residential"), ("b", "datacenter"), ("b", "residential"),
    ]
    assert len(results) == 4
    assert rotator.dropped == ["http://dc-bad:1"]
    assert "FAIL" in capsys.readouterr().out


def test_measure_through_the_mock_proxy():
    body = PAGES[START_URL]
    with MockProxy(PAGES) as proxy:
        result = compare.measure(START_URL, proxy.url("u", "p"), "datacenter", expect="product_pod")
        missing = compare.measure(START_URL, proxy.url("u", "p"), "datacenter", expect="not on the page")
    assert result.ok and result.status == 200
    # Body plus a status line and a few headers.
    assert len(body) < result.bytes_received < len(body) + 300
    assert not missing.ok and missing.error == "expected text not found"


def test_measure_counts_a_407_as_failure():
    with MockProxy(PAGES) as proxy:
        result = compare.measure(START_URL, proxy.url(), "residential")
    assert not result.ok
    assert result.status == 407
    assert result.error == "HTTP 407"


def test_measure_connection_error():
    with MockProxy(PAGES) as proxy:
        dead_port = proxy.port
    result = compare.measure(START_URL, f"http://u:p@127.0.0.1:{dead_port}", "datacenter", timeout=5)
    assert not result.ok
    assert result.status is None
    assert result.error  # e.g. ProxyError


def test_sources_from_env_skips_unconfigured_types(capsys):
    env = {"IPROYAL_USERNAME": "u", "IPROYAL_PASSWORD": "p", "PROXY_URL": "http://ignored:1"}
    sources = compare.sources_from_env(env, ["datacenter", "residential"])
    assert list(sources) == ["residential"]
    assert sources["residential"].next() == "http://u:p@geo.iproyal.com:12321"
    assert "Skipping datacenter" in capsys.readouterr().out
