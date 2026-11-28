from decimal import Decimal
from pathlib import Path

from llm_ledger.ledger import Price, Usage, aggregate, load_prices, load_usage, price_for

FIXTURES = Path(__file__).parent / "fixtures"


def usage(**kw):
    base = {
        "timestamp": "2026-11-10T09:00:00Z",
        "user": "alice",
        "team": "search",
        "app": "assistant",
        "provider": "azure",
        "model": "gpt-x",
        "input_tokens": 1_000_000,
        "output_tokens": 0,
        "cached_input_tokens": 0,
    }
    base.update(kw)
    return Usage.from_record(base)


def test_input_output_and_cached_tokens_are_priced_separately():
    prices = [Price("azure", "gpt-x", Decimal(2), Decimal(8), Decimal("0.5"), "EUR", "2026-01-01")]
    u = usage(input_tokens=1_500_000, cached_input_tokens=500_000, output_tokens=250_000)
    report = aggregate([u], prices, by="team")
    # 1.0 M fresh input x 2 + 0.5 M cached x 0.5 + 0.25 M output x 8
    assert report.rows["search"].cost == Decimal("4.25")
    assert report.currency == "EUR"


def test_a_model_missing_from_the_price_book_is_unpriced_never_zero():
    prices = [Price("azure", "gpt-x", Decimal(2), Decimal(8), None, "EUR", "2026-01-01")]
    report = aggregate([usage(model="unknown-model")], prices, by="team")
    assert "search" not in report.rows
    assert len(report.unpriced) == 1
    assert report.unpriced[0].model == "unknown-model"


def test_each_record_uses_the_price_in_force_on_its_date():
    prices = [
        Price("azure", "gpt-x", Decimal(2), Decimal(8), None, "EUR", "2026-01-01"),
        Price("azure", "gpt-x", Decimal(1), Decimal(4), None, "EUR", "2026-11-15"),
    ]
    before = usage(timestamp="2026-11-14T23:59:00Z")
    after = usage(timestamp="2026-11-15T00:00:00Z")
    assert price_for(before, prices).input_per_mtok == Decimal(2)
    assert price_for(after, prices).input_per_mtok == Decimal(1)
    assert aggregate([before, after], prices, by="team").rows["search"].cost == Decimal(3)


def test_a_record_before_any_price_is_unpriced():
    prices = [Price("azure", "gpt-x", Decimal(2), Decimal(8), None, "EUR", "2026-12-01")]
    report = aggregate([usage()], prices, by="team")
    assert len(report.unpriced) == 1


def test_cached_tokens_without_a_cached_price_use_the_input_price():
    prices = [Price("azure", "gpt-x", Decimal(2), Decimal(8), None, "EUR", "2026-01-01")]
    u = usage(input_tokens=1_000_000, cached_input_tokens=1_000_000)
    assert aggregate([u], prices, by="team").rows["search"].cost == Decimal(2)


def test_group_by_user_and_app():
    prices = [Price("azure", "gpt-x", Decimal(2), Decimal(8), None, "EUR", "2026-01-01")]
    records = [usage(user="alice", app="a"), usage(user="bob", app="b"), usage(user="bob", app="a")]
    by_user = aggregate(records, prices, by="user").rows
    assert by_user["bob"].cost == Decimal(4) and by_user["bob"].requests == 2
    assert set(aggregate(records, prices, by="app").rows) == {"a", "b"}


def test_mixed_currencies_are_refused():
    prices = [
        Price("azure", "gpt-x", Decimal(2), Decimal(8), None, "EUR", "2026-01-01"),
        Price("aws", "model-y", Decimal(2), Decimal(8), None, "USD", "2026-01-01"),
    ]
    try:
        aggregate([usage(), usage(provider="aws", model="model-y")], prices, by="team")
    except ValueError as e:
        assert "currency" in str(e)
    else:
        raise AssertionError("mixed currencies must be refused")


def test_month_filter():
    prices = [Price("azure", "gpt-x", Decimal(2), Decimal(8), None, "EUR", "2026-01-01")]
    records = [usage(timestamp="2026-10-31T23:00:00Z"), usage(timestamp="2026-11-01T00:00:00Z")]
    assert aggregate(records, prices, by="team", month="2026-11").rows["search"].requests == 1


def test_loads_csv_and_jsonl():
    prices = load_prices(FIXTURES / "prices.csv")
    assert prices[0].cached_input_per_mtok is None
    assert len(load_usage(FIXTURES / "usage.csv")) == 3
    assert len(load_usage(FIXTURES / "usage.jsonl")) == 3
