import random

import pytest

from proxy_config import (
    DatacenterRotator,
    GatewayProxy,
    ProxyConfigError,
    build_password,
    build_proxy_url,
    datacenter_proxies_from_env,
    describe,
    new_session_id,
    parse_datacenter_proxies,
    parse_proxy_entry,
    proxy_source_from_env,
    proxy_url_from_env,
    redact,
    split_proxy_url,
    try_proxies,
)

DC_URL = "http://1a725103c093:d510a22638@45.12.106.20:12323"


def test_rotating_url_has_no_session():
    url = build_proxy_url("user", "pass")
    assert url == "http://user:pass@geo.iproyal.com:12321"


def test_country_and_sticky_session_follow_iproyal_syntax():
    url = build_proxy_url("user", "pass", country="US", session="ab12CD34", lifetime="10m")
    assert url == "http://user:pass_country-us_session-ab12CD34_lifetime-10m@geo.iproyal.com:12321"


def test_session_defaults_to_ten_minutes():
    assert build_password("pass", session="abcd1234") == "pass_session-abcd1234_lifetime-10m"


def test_state_and_city_targeting():
    assert build_password("p", country="us", state="California") == "p_country-us_state-california"
    assert build_password("p", country="de", city="Berlin") == "p_country-de_city-berlin"


def test_multiple_countries_keep_the_comma():
    url = build_proxy_url("user", "pass", country="dk,it,ie")
    assert "pass_country-dk,it,ie@" in url


def test_socks5_uses_its_own_port():
    assert build_proxy_url("u", "p", scheme="socks5").endswith("@geo.iproyal.com:32325")


def test_special_characters_in_credentials_are_encoded():
    url = build_proxy_url("user@example", "p:ss/word")
    assert url.startswith("http://user%40example:p%3Ass%2Fword@")


@pytest.mark.parametrize("session", ["short", "toolong123", "ab12cd3!"])
def test_bad_session_ids_are_rejected(session):
    with pytest.raises(ProxyConfigError):
        build_password("p", session=session)


@pytest.mark.parametrize("lifetime", ["0s", "8d", "10", "1h30m", "5w"])
def test_bad_lifetimes_are_rejected(lifetime):
    with pytest.raises(ProxyConfigError):
        build_password("p", session="abcd1234", lifetime=lifetime)


@pytest.mark.parametrize("lifetime", ["1s", "59m", "24h", "7d"])
def test_lifetime_limits(lifetime):
    assert build_password("p", session="abcd1234", lifetime=lifetime).endswith(lifetime)


def test_state_needs_us_and_city_needs_a_country():
    with pytest.raises(ProxyConfigError):
        build_password("p", country="de", state="bavaria")
    with pytest.raises(ProxyConfigError):
        build_password("p", city="paris")


def test_lifetime_without_session_is_an_error():
    with pytest.raises(ProxyConfigError):
        build_password("p", lifetime="10m")


def test_new_session_id_is_eight_alphanumerics():
    ids = {new_session_id() for _ in range(50)}
    assert all(len(i) == 8 and i.isalnum() for i in ids)
    assert len(ids) > 1


def test_env_proxy_url_overrides_everything():
    env = {"PROXY_URL": "http://other:proxy@10.0.0.1:8080", "IPROYAL_USERNAME": "u"}
    assert proxy_url_from_env(env) == "http://other:proxy@10.0.0.1:8080"


def test_env_iproyal_settings():
    env = {
        "IPROYAL_USERNAME": "u",
        "IPROYAL_PASSWORD": "p",
        "IPROYAL_COUNTRY": "gb",
        "IPROYAL_SESSION": "",
        "IPROYAL_LIFETIME": "10m",
    }
    # An empty session means rotating, so the lifetime is dropped.
    assert proxy_url_from_env(env) == "http://u:p_country-gb@geo.iproyal.com:12321"


def test_env_overrides_from_code():
    env = {"IPROYAL_USERNAME": "u", "IPROYAL_PASSWORD": "p", "IPROYAL_COUNTRY": "gb"}
    url = proxy_url_from_env(env, country="us", session="abcd1234", lifetime="30m")
    assert url == "http://u:p_country-us_session-abcd1234_lifetime-30m@geo.iproyal.com:12321"


def test_missing_credentials_explain_what_to_do():
    with pytest.raises(ProxyConfigError, match="Copy .env.example"):
        proxy_url_from_env({})


# --- Splitting and redacting ---------------------------------------------------


def test_split_proxy_url_decodes_credentials():
    url = build_proxy_url("user@example", "p:ss_country-dk,it")
    server, username, password = split_proxy_url(url)
    assert server == "http://geo.iproyal.com:12321"
    assert username == "user@example"
    assert password == "p:ss_country-dk,it"


def test_split_proxy_url_without_credentials():
    assert split_proxy_url("http://45.12.106.20:12323") == ("http://45.12.106.20:12323", None, None)


@pytest.mark.parametrize("bad", ["45.12.106.20:12323", "http://host", "http://host:notaport"])
def test_split_proxy_url_needs_scheme_host_and_port(bad):
    with pytest.raises(ProxyConfigError):
        split_proxy_url(bad)


def test_redact_hides_the_password():
    assert redact(DC_URL) == "http://1a725103c093:***@45.12.106.20:12323"
    assert redact("http://45.12.106.20:12323") == "http://45.12.106.20:12323"


# --- Datacenter list parsing ---------------------------------------------------


@pytest.mark.parametrize(
    "entry",
    [
        DC_URL,
        "1a725103c093:d510a22638@45.12.106.20:12323",
        "45.12.106.20:12323:1a725103c093:d510a22638",
        "1a725103c093:d510a22638:45.12.106.20:12323",
    ],
)
def test_datacenter_entry_formats(entry):
    assert parse_proxy_entry(entry) == DC_URL


def test_whitelisted_ip_entry_has_no_credentials():
    assert parse_proxy_entry("45.12.106.20:12323") == "http://45.12.106.20:12323"


def test_socks5_scheme_for_bare_entries():
    url = parse_proxy_entry("45.12.106.20:12324:user:pass", scheme="socks5")
    assert url == "socks5://user:pass@45.12.106.20:12324"
    # A full URL keeps its own scheme.
    assert parse_proxy_entry(DC_URL, scheme="socks5") == DC_URL


def test_password_with_special_characters_is_encoded():
    url = parse_proxy_entry("45.12.106.20:12323:user:p@ss:word")
    assert url == "http://user:p%40ss%3Aword@45.12.106.20:12323"
    assert split_proxy_url(url)[2] == "p@ss:word"


@pytest.mark.parametrize("bad", ["just-a-host", "45.12.106.20:99999", "a:b:c", "user:pass:host:port"])
def test_bad_datacenter_entries(bad):
    with pytest.raises(ProxyConfigError):
        parse_proxy_entry(bad)


def test_list_parsing_commas_newlines_comments_and_duplicates():
    text = """
    # My datacenter order
    45.12.106.20:12323:u:p, 45.12.106.21:12323:u:p
    45.12.106.22:12323:u:p
    45.12.106.20:12323:u:p
    """
    assert parse_datacenter_proxies(text) == [
        "http://u:p@45.12.106.20:12323",
        "http://u:p@45.12.106.21:12323",
        "http://u:p@45.12.106.22:12323",
    ]


def test_list_from_env_comma_separated():
    env = {"IPROYAL_DATACENTER_PROXIES": "45.12.106.20:12323:u:p,45.12.106.21:12323:u:p"}
    assert len(datacenter_proxies_from_env(env)) == 2


def test_list_from_env_file_path(tmp_path):
    path = tmp_path / "proxies.txt"
    path.write_text("45.12.106.20:12324:u:p\n45.12.106.21:12324:u:p\n", encoding="utf-8")
    env = {"IPROYAL_DATACENTER_PROXIES": str(path), "IPROYAL_DATACENTER_SCHEME": "socks5"}
    assert datacenter_proxies_from_env(env) == [
        "socks5://u:p@45.12.106.20:12324",
        "socks5://u:p@45.12.106.21:12324",
    ]


def test_missing_datacenter_list_explains_what_to_do():
    with pytest.raises(ProxyConfigError, match="IPROYAL_DATACENTER_PROXIES"):
        datacenter_proxies_from_env({})


# --- Rotation ------------------------------------------------------------------

A, B, C = "http://u:p@10.0.0.1:1", "http://u:p@10.0.0.2:1", "http://u:p@10.0.0.3:1"


def test_round_robin_cycles_in_order():
    rotator = DatacenterRotator([A, B, C])
    assert [rotator.next() for _ in range(7)] == [A, B, C, A, B, C, A]


def test_random_strategy_picks_from_the_list():
    rotator = DatacenterRotator([A, B, C], strategy="random", rng=random.Random(1))
    picks = [rotator.next() for _ in range(30)]
    assert set(picks) == {A, B, C}


def test_proxy_is_dropped_after_max_failures_in_a_row():
    rotator = DatacenterRotator([A, B, C], max_failures=2)
    rotator.report_failure(B)
    rotator.report_success(B)  # resets the count
    rotator.report_failure(B)
    assert rotator.active == [A, B, C]
    rotator.report_failure(B)
    assert rotator.active == [A, C]
    assert rotator.dropped == [B]


def test_round_robin_continues_correctly_after_a_drop():
    rotator = DatacenterRotator([A, B, C], max_failures=1)
    assert rotator.next() == A
    assert rotator.next() == B
    rotator.report_failure(A)  # dropped from before the current position
    assert [rotator.next() for _ in range(4)] == [C, B, C, B]


def test_no_proxies_left_raises():
    rotator = DatacenterRotator([A], max_failures=1)
    rotator.report_failure(A)
    with pytest.raises(ProxyConfigError, match="No datacenter proxies left"):
        rotator.next()


def test_rotator_rejects_bad_settings():
    with pytest.raises(ProxyConfigError):
        DatacenterRotator([])
    with pytest.raises(ProxyConfigError):
        DatacenterRotator([A], strategy="weighted")
    with pytest.raises(ProxyConfigError):
        DatacenterRotator([A], max_failures=0)


def test_try_proxies_moves_on_and_reports():
    rotator = DatacenterRotator([A, B], max_failures=1)

    def call(proxy):
        if proxy == A:
            raise ConnectionError("refused")
        return f"ok via {proxy}"

    assert try_proxies(rotator, call, backoff=0) == f"ok via {B}"
    assert rotator.dropped == [A]


def test_try_proxies_raises_the_last_error():
    calls = []

    def call(proxy):
        calls.append(proxy)
        raise TimeoutError("slow")

    with pytest.raises(TimeoutError):
        try_proxies(GatewayProxy(A), call, attempts=3, backoff=0)
    assert calls == [A, A, A]


# --- Choosing the source -------------------------------------------------------


def test_source_defaults_to_the_residential_gateway():
    source = proxy_source_from_env({"IPROYAL_USERNAME": "u", "IPROYAL_PASSWORD": "p"})
    assert isinstance(source, GatewayProxy)
    assert source.next() == source.next() == "http://u:p@geo.iproyal.com:12321"


def test_source_datacenter_from_env():
    env = {
        "IPROYAL_PROXY_TYPE": "datacenter",
        "IPROYAL_DATACENTER_PROXIES": "10.0.0.1:1:u:p,10.0.0.2:1:u:p",
        "IPROYAL_DATACENTER_ROTATION": "random",
    }
    source = proxy_source_from_env(env)
    assert isinstance(source, DatacenterRotator)
    assert source.strategy == "random"
    assert describe(source) == "2 datacenter proxies, random"


def test_source_type_argument_beats_env():
    env = {
        "IPROYAL_PROXY_TYPE": "datacenter",
        "IPROYAL_USERNAME": "u",
        "IPROYAL_PASSWORD": "p",
    }
    assert isinstance(proxy_source_from_env(env, proxy_type="residential"), GatewayProxy)


def test_source_proxy_url_overrides_both_types():
    env = {"PROXY_URL": "http://other:proxy@10.0.0.9:8080", "IPROYAL_PROXY_TYPE": "datacenter"}
    source = proxy_source_from_env(env)
    assert source.next() == "http://other:proxy@10.0.0.9:8080"
    assert describe(source) == "http://other:***@10.0.0.9:8080"


def test_source_unknown_type():
    with pytest.raises(ProxyConfigError, match="proxy type"):
        proxy_source_from_env({"IPROYAL_USERNAME": "u", "IPROYAL_PASSWORD": "p"}, proxy_type="mobile")
