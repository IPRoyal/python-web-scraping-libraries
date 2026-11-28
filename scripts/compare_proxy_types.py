"""Run the same small scrape through datacenter and residential proxies.

For each proxy type it prints the success rate, the median response time and
the bytes received, so you can measure both on your own target before you
choose one. Requests alternate between the types, URL by URL.

    python scripts/compare_proxy_types.py                      # 5 books.toscrape.com pages
    python scripts/compare_proxy_types.py --pages 10 --rounds 2
    python scripts/compare_proxy_types.py --urls https://example.com/a https://example.com/b --expect "<title>"
    python scripts/compare_proxy_types.py --csv results.csv    # every request, for your own analysis

Needs IPROYAL_USERNAME and IPROYAL_PASSWORD for residential and
IPROYAL_DATACENTER_PROXIES for datacenter. A type with no settings is skipped.
PROXY_URL is ignored here. Check the target site's terms before you point
this at it, and keep the run small.

What counts:
- success: HTTP 200 and, if you pass --expect, that text in the body
- time: from sending the request to the last byte of the body
- bytes: status line, headers and body as received (the compressed size when
  the site compresses), counted by this script. The request and TLS overhead
  aren't counted, so your IPRoyal dashboard is the place to check billed
  traffic.
"""

from __future__ import annotations

import argparse
import csv
import os
import statistics
import sys
import time
from dataclasses import asdict, dataclass, fields
from typing import Dict, Iterable, List, Optional, Sequence

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import requests  # noqa: E402

from books_site import START_URL, listing_urls  # noqa: E402
from proxy_config import (  # noqa: E402
    DatacenterRotator,
    GatewayProxy,
    ProxyConfigError,
    ProxySource,
    datacenter_proxies_from_env,
    load_dotenv_if_present,
    proxy_url_from_env,
)

BOOKS_EXPECT = "product_pod"


@dataclass
class Result:
    proxy_type: str
    url: str
    ok: bool
    status: Optional[int]
    seconds: float
    bytes_received: int
    error: str = ""


@dataclass
class Summary:
    proxy_type: str
    requests: int
    successes: int
    success_rate: float
    median_seconds: Optional[float]
    total_bytes: int
    bytes_per_request: float


def response_bytes(response: requests.Response) -> int:
    """Status line + headers + body bytes as they came over the connection."""
    status_line = len(f"HTTP/1.1 {response.status_code} {response.reason}\r\n".encode("latin-1", "replace"))
    headers = sum(len(name) + len(value) + 4 for name, value in response.raw.headers.items())
    # urllib3 counts the body bytes it read before decompressing them.
    body = response.raw.tell()
    return status_line + headers + 2 + body


def measure(url: str, proxy_url: str, proxy_type: str, expect: Optional[str] = None, timeout: float = 30) -> Result:
    start = time.perf_counter()
    try:
        response = requests.get(url, proxies={"http": proxy_url, "https": proxy_url}, timeout=timeout)
    except requests.RequestException as exc:
        return Result(proxy_type, url, False, None, time.perf_counter() - start, 0, exc.__class__.__name__)
    seconds = time.perf_counter() - start
    error = ""
    if response.status_code != 200:
        error = f"HTTP {response.status_code}"
    elif expect is not None and expect.encode("utf-8") not in response.content:
        error = "expected text not found"
    return Result(proxy_type, url, not error, response.status_code, seconds, response_bytes(response), error)


def summarize(results: Iterable[Result]) -> List[Summary]:
    """One summary per proxy type, in the order the types first appear.

    The median time counts successful requests only. Bytes count every
    response, failed ones included, because those use traffic too.
    """
    grouped: Dict[str, List[Result]] = {}
    for result in results:
        grouped.setdefault(result.proxy_type, []).append(result)
    summaries = []
    for proxy_type, group in grouped.items():
        ok_times = [r.seconds for r in group if r.ok]
        total_bytes = sum(r.bytes_received for r in group)
        summaries.append(
            Summary(
                proxy_type=proxy_type,
                requests=len(group),
                successes=len(ok_times),
                success_rate=len(ok_times) / len(group),
                median_seconds=statistics.median(ok_times) if ok_times else None,
                total_bytes=total_bytes,
                bytes_per_request=total_bytes / len(group),
            )
        )
    return summaries


def format_table(summaries: Sequence[Summary]) -> str:
    header = f"{'proxy type':<12} {'requests':>8} {'success':>8} {'median time':>12} {'bytes total':>12} {'KB/request':>11}"
    lines = [header, "-" * len(header)]
    for s in summaries:
        median = f"{s.median_seconds:.2f} s" if s.median_seconds is not None else "n/a"
        lines.append(
            f"{s.proxy_type:<12} {s.requests:>8} {s.success_rate:>8.0%} {median:>12} "
            f"{s.total_bytes:>12,} {s.bytes_per_request / 1000:>11.1f}"
        )
    return "\n".join(lines)


def run_comparison(
    urls: Sequence[str],
    sources: Dict[str, ProxySource],
    *,
    rounds: int = 1,
    expect: Optional[str] = None,
    timeout: float = 30,
    pause: float = 0.5,
    measure_fn=measure,
) -> List[Result]:
    """Alternate between proxy types URL by URL, so both see the same conditions."""
    results = []
    for _round in range(rounds):
        for url in urls:
            for proxy_type, source in sources.items():
                proxy = source.next()
                result = measure_fn(url, proxy, proxy_type, expect, timeout)
                (source.report_success if result.ok else source.report_failure)(proxy)
                results.append(result)
                line = f"{proxy_type:<12} {'ok  ' if result.ok else 'FAIL'} {result.seconds:6.2f} s  {url} {result.error}"
                print(line.rstrip())
                if pause:
                    time.sleep(pause)
    return results


def sources_from_env(env: Dict[str, str], types: Sequence[str]) -> Dict[str, ProxySource]:
    env = dict(env)
    env.pop("PROXY_URL", None)
    sources: Dict[str, ProxySource] = {}
    for proxy_type in types:
        try:
            if proxy_type == "datacenter":
                sources["datacenter"] = DatacenterRotator(datacenter_proxies_from_env(env))
            else:
                sources["residential"] = GatewayProxy(proxy_url_from_env(env))
        except ProxyConfigError as exc:
            print(f"Skipping {proxy_type}: {exc}")
    return sources


def write_results_csv(results: Sequence[Result], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=[f.name for f in fields(Result)])
        writer.writeheader()
        for result in results:
            writer.writerow(asdict(result))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pages", type=int, default=5, help="books.toscrape.com listing pages (default 5)")
    parser.add_argument("--urls", nargs="+", help="your own URLs instead of the practice site")
    parser.add_argument("--expect", help="text a successful page must contain")
    parser.add_argument("--rounds", type=int, default=1, help="times to repeat the URL list")
    parser.add_argument("--types", nargs="+", choices=["datacenter", "residential"], default=["datacenter", "residential"])
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--pause", type=float, default=0.5, help="seconds between requests")
    parser.add_argument("--csv", metavar="PATH", help="save every request's result to a CSV file")
    args = parser.parse_args()

    load_dotenv_if_present()
    sources = sources_from_env(dict(os.environ), args.types)
    if not sources:
        print("No proxy type configured. See .env.example.")
        return 1

    urls = args.urls or listing_urls(args.pages, START_URL)
    expect = args.expect if args.urls else (args.expect or BOOKS_EXPECT)
    results = run_comparison(urls, sources, rounds=args.rounds, expect=expect, timeout=args.timeout, pause=args.pause)
    print()
    print(format_table(summarize(results)))
    print("\nBytes are counted by this script (status line, headers, body). Check billed traffic in your IPRoyal dashboard.")
    if args.csv:
        write_results_csv(results, args.csv)
        print("Saved every request to", args.csv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
