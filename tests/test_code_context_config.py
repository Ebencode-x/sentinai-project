from src.services.code_context import parse_csv, parse_source_pairs


def test_parse_csv_trims_and_drops_empty_items():
    assert parse_csv(" /app , ,/srv/app/ ,") == ("/app", "/srv/app/")


def test_parse_csv_empty_value():
    assert parse_csv("") == ()


def test_source_pairs_valid():
    assert parse_source_pairs("acc1/web, acc2/api") == frozenset({("acc1", "web"), ("acc2", "api")})


def test_source_pairs_ignore_malformed_items():
    assert parse_source_pairs("web, /api, acc1/, acc1/web") == frozenset({("acc1", "web")})


def test_source_pairs_name_may_contain_a_slash():
    assert parse_source_pairs("acc1/team/web") == frozenset({("acc1", "team/web")})


def test_source_pairs_empty_value_means_off():
    assert parse_source_pairs("") == frozenset()
