from decimal import Decimal

import pytest
from otel_helpers import span, traces, write

from llm_ledger.ledger import Price, aggregate
from llm_ledger.otel import load_otel

PRICES = [
    Price(
        provider="azure.ai.openai",
        model="gpt-x",
        input_per_mtok=Decimal(2),
        output_per_mtok=Decimal(10),
        cached_input_per_mtok=Decimal("0.2"),
        currency="EUR",
        valid_from="2026-01-01",
        cache_write_per_mtok=Decimal("2.5"),
    )
]


def test_otel_reads_cache_writes_beside_cache_reads(tmp_path):
    s = span(gen_ai__usage__cache_read__input_tokens=400, gen_ai__usage__cache_creation__input_tokens=500)
    [u] = load_otel(write(tmp_path, traces(s)))
    # the OpenTelemetry contract: input_tokens already counts the cached and the cache-written tokens
    assert (u.input_tokens, u.cached_input_tokens, u.cache_write_input_tokens) == (1000, 400, 500)


def test_cache_writes_from_otel_are_priced_at_the_cache_write_price(tmp_path):
    s = span(gen_ai__usage__cache_read__input_tokens=400, gen_ai__usage__cache_creation__input_tokens=500)
    report = aggregate(load_otel(write(tmp_path, traces(s))), PRICES, by="team")
    # 100 fresh x 2 + 400 read x 0.2 + 500 written x 2.5 + 200 out x 10, per million
    expected = (Decimal(100) * 2 + Decimal(400) * Decimal("0.2") + Decimal(500) * Decimal("2.5") + Decimal(200) * 10) / 1_000_000
    assert report.rows["search"].cost == expected
    assert report.rows["search"].cache_write_input_tokens == 500


def test_otel_without_cache_writes_counts_zero(tmp_path):
    [u] = load_otel(write(tmp_path, traces(span())))
    assert u.cache_write_input_tokens == 0


def test_otel_cache_reads_and_writes_beyond_the_input_fail_loudly(tmp_path):
    s = span(gen_ai__usage__cache_read__input_tokens=600, gen_ai__usage__cache_creation__input_tokens=500)
    with pytest.raises(ValueError, match="exceed input tokens"):
        load_otel(write(tmp_path, traces(s)))


def test_otel_negative_cache_writes_fail_loudly(tmp_path):
    s = span(gen_ai__usage__cache_creation__input_tokens=-5)
    with pytest.raises(ValueError):
        load_otel(write(tmp_path, traces(s)))


def test_cache_writes_alone_beyond_the_input_fail_loudly(tmp_path):
    with pytest.raises(ValueError, match="exceed input tokens"):
        load_otel(write(tmp_path, traces(span(gen_ai__usage__cache_creation__input_tokens=1001))))


def test_a_fractional_cache_write_fails_loudly(tmp_path):
    s = span(gen_ai__usage__cache_creation__input_tokens="12.5")
    with pytest.raises(ValueError, match="cache-written input tokens is not a whole number"):
        load_otel(write(tmp_path, traces(s)))


@pytest.mark.parametrize("order", ["gateway first", "sdk first"])
def test_two_spans_of_one_call_keep_the_cache_detail_whatever_the_order(tmp_path, order):
    gateway = span(gen_ai__response__id="resp-1")
    sdk = span(gen_ai__response__id="resp-1", gen_ai__usage__cache_creation__input_tokens=500, team__id=None)
    spans = (gateway, sdk) if order == "gateway first" else (sdk, gateway)
    [u] = load_otel(write(tmp_path, traces(*spans)))
    assert (u.input_tokens, u.cache_write_input_tokens) == (1000, 500)
