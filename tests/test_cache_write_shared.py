from decimal import Decimal

import pytest

from llm_ledger.bedrock import from_bedrock
from llm_ledger.cli import main
from llm_ledger.ledger import Price, Usage, aggregate
from llm_ledger.shared import SharedCost, allocate, load_shared

PRICE_HEADER = "provider,model,input_per_mtok,output_per_mtok,cached_input_per_mtok,cache_write_per_mtok,currency,valid_from\n"


def test_cache_writes_are_priced_at_their_own_rate():
    p = Price("anthropic", "m", Decimal(3), Decimal(15), Decimal("0.3"), "EUR", "2026-01-01", Decimal("3.75"))
    u = Usage("2026-11-03T09:00:00Z", "a", "t", "x", "anthropic", "m", 1_000_000, 0, 200_000, cache_write_input_tokens=300_000)
    r = aggregate([u], [p])
    # 0.5 M fresh x 3 + 0.2 M cached x 0.3 + 0.3 M written x 3.75
    assert r.total == Decimal("2.685")
    assert r.rows["t"].cache_write_input_tokens == 300_000


def test_without_a_cache_write_price_writes_cost_the_input_rate():
    p = Price("anthropic", "m", Decimal(3), Decimal(15), None, "EUR", "2026-01-01")
    u = Usage("2026-11-03T09:00:00Z", "a", "t", "x", "anthropic", "m", 1_000_000, 0, 0, cache_write_input_tokens=300_000)
    assert aggregate([u], [p]).total == Decimal(3)


def test_native_records_refuse_more_cached_and_written_tokens_than_input():
    with pytest.raises(ValueError):
        Usage.from_record(
            {
                "timestamp": "2026-11-03",
                "provider": "p",
                "model": "m",
                "input_tokens": 10,
                "cached_input_tokens": 6,
                "cache_write_input_tokens": 5,
            }
        )


def test_bedrock_cache_writes_are_kept_apart():
    u = from_bedrock(
        {
            "timestamp": "2026-11-03T12:00:00Z",
            "modelId": "m",
            "input": {"inputTokenCount": 100, "cacheReadInputTokenCount": 50, "cacheWriteInputTokenCount": 30},
            "output": {"outputTokenCount": 0},
        }
    )
    assert (u.input_tokens, u.cached_input_tokens, u.cache_write_input_tokens) == (180, 50, 30)


def test_shared_costs_are_split_in_proportion_to_each_teams_cost():
    shared = [SharedCost("2026-11", "PTU gpt-x", Decimal(1000), "EUR", "")]
    rows = {"search": Decimal(30), "legal": Decimal(10)}
    split = {sh.group: sh.amount for sh in allocate(shared, {"2026-11": rows})}
    assert split == {"search": Decimal(750), "legal": Decimal(250)}


def test_shared_costs_can_be_limited_to_one_provider():
    shared = [SharedCost("2026-11", "PTU", Decimal(100), "EUR", "azure")]
    all_providers = {"2026-11": {"search": Decimal(90), "legal": Decimal(30)}}
    azure_only = {("2026-11", "azure"): {"search": Decimal(10), "legal": Decimal(30)}}
    split = {sh.group: sh.amount for sh in allocate(shared, all_providers, azure_only)}
    assert split == {"search": Decimal(25), "legal": Decimal(75)}


def test_a_shared_cost_without_usage_that_month_is_refused():
    with pytest.raises(ValueError, match="2026-12"):
        allocate([SharedCost("2026-12", "PTU", Decimal(100), "EUR", "")], {"2026-11": {"a": Decimal(1)}})


def test_report_cli_adds_shared_costs(tmp_path, capsys):
    usage = tmp_path / "usage.csv"
    usage.write_text(
        "timestamp,team,provider,model,input_tokens,output_tokens\n"
        "2026-11-03T09:00:00Z,search,azure,gpt-x,3000000,0\n"
        "2026-11-04T09:00:00Z,legal,azure,gpt-x,1000000,0\n"
    )
    prices = tmp_path / "prices.csv"
    prices.write_text(PRICE_HEADER + "azure,gpt-x,2,8,,,EUR,2026-01-01\n")
    shared = tmp_path / "shared.csv"
    shared.write_text("month,label,amount,currency,provider\n2026-11,PTU gpt-x,100,EUR,azure\n")
    assert main(["report", "--usage", str(usage), "--prices", str(prices), "--shared", str(shared)]) == 0
    out = capsys.readouterr().out
    # search: 6 + 75 = 81; legal: 2 + 25 = 27; total 108
    assert "81.00" in out and "27.00" in out and "108.00" in out
    assert "shared" in out.lower()


def test_load_shared_rejects_bad_lines(tmp_path):
    p = tmp_path / "shared.csv"
    p.write_text("month,label,amount,currency\n2026-11,PTU,abc,EUR\n")
    with pytest.raises(ValueError):
        load_shared(p)


def test_shares_are_rounded_to_the_cent_and_add_up_to_the_amount():
    shared = [SharedCost("2026-11", "PTU", Decimal(100), "EUR", "")]
    shares = allocate(shared, {"2026-11": {"a": Decimal(1), "b": Decimal(1), "c": Decimal(1)}})
    assert sum(sh.amount for sh in shares) == Decimal(100)
    assert sorted(sh.amount for sh in shares) == [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "-5", ""])
def test_load_shared_rejects_amounts_that_are_not_finite_or_negative(tmp_path, amount):
    p = tmp_path / "shared.csv"
    p.write_text(f"month,label,amount,currency\n2026-11,PTU,{amount},EUR\n")
    with pytest.raises(ValueError):
        load_shared(p)


@pytest.mark.parametrize("month", ["2026-13", "abcd-ef", "2026"])
def test_load_shared_rejects_bad_months(tmp_path, month):
    p = tmp_path / "shared.csv"
    p.write_text(f"month,label,amount,currency\n{month},PTU,1,EUR\n")
    with pytest.raises(ValueError):
        load_shared(p)


def test_a_zero_price_in_a_json_lines_price_book_is_kept(tmp_path):
    from llm_ledger.ledger import load_prices

    p = tmp_path / "prices.jsonl"
    p.write_text(
        '{"provider": "p", "model": "m", "input_per_mtok": 1, "output_per_mtok": 1, "cached_input_per_mtok": 0,'
        ' "cache_write_per_mtok": 0, "currency": "EUR", "valid_from": "2026-01-01"}\n'
    )
    [price] = load_prices(p)
    assert (price.cached_input_per_mtok, price.cache_write_per_mtok) == (Decimal(0), Decimal(0))


def test_the_provider_of_a_shared_cost_ignores_case():
    shared = [SharedCost("2026-11", "PTU", Decimal(10), "EUR", "Azure")]
    shares = allocate(shared, {}, {("2026-11", "azure"): {"a": Decimal(1)}})
    assert shares[0].amount == Decimal(10)


def _files(tmp_path, usage_rows, shared_rows):
    usage = tmp_path / "usage.csv"
    usage.write_text("timestamp,team,provider,model,input_tokens,output_tokens\n" + usage_rows)
    prices = tmp_path / "prices.csv"
    prices.write_text(PRICE_HEADER + "azure,gpt-x,2,8,,,EUR,2026-01-01\n")
    shared = tmp_path / "shared.csv"
    shared.write_text("month,label,amount,currency,provider\n" + shared_rows)
    return str(usage), str(prices), str(shared)


def test_focus_rows_of_shared_costs_keep_provider_and_label_and_add_up(tmp_path):
    import csv

    usage, prices, shared = _files(
        tmp_path,
        "2026-11-03T09:00:00Z,a,azure,gpt-x,1000000,0\n2026-11-03T09:00:00Z,b,azure,gpt-x,1000000,0\n"
        "2026-11-03T09:00:00Z,c,azure,gpt-x,1000000,0\n2026-12-03T09:00:00Z,a,azure,gpt-x,1000000,0\n",
        "2026-11,PTU gpt-x,100,EUR,azure\n2026-12,Platform fee,10,EUR,\n",
    )
    out = tmp_path / "focus.csv"
    assert main(["report", "--usage", usage, "--prices", prices, "--shared", shared, "--focus", str(out)]) == 0
    rows = [r for r in csv.DictReader(out.open()) if r["x_SharedCost"]]
    nov = [r for r in rows if r["ChargePeriodStart"].startswith("2026-11")]
    assert sum(Decimal(r["BilledCost"]) for r in nov) == Decimal(100)
    assert {r["ProviderName"] for r in nov} == {"azure"} and {r["SkuId"] for r in nov} == {"PTU gpt-x"}
    dec = [r for r in rows if r["ChargePeriodStart"].startswith("2026-12")]
    assert [(r["ProviderName"], r["BilledCost"]) for r in dec] == [("shared", "10.00")]


def test_month_filters_shared_costs_and_bad_months_are_refused(tmp_path, capsys):
    usage, prices, shared = _files(
        tmp_path,
        "2026-11-03T09:00:00Z,a,azure,gpt-x,1000000,0\n2026-12-03T09:00:00Z,a,azure,gpt-x,1000000,0\n",
        "2026-11,PTU,100,EUR,azure\n2026-12,PTU,50,EUR,azure\n",
    )
    assert main(["report", "--usage", usage, "--prices", prices, "--shared", shared, "--month", "2026-12"]) == 0
    assert "52.00" in capsys.readouterr().out
    assert main(["report", "--usage", usage, "--prices", prices, "--month", "2026"]) == 2


def test_shared_cost_in_another_currency_or_on_an_absent_provider_is_refused(tmp_path):
    usage, prices, shared = _files(tmp_path, "2026-11-03T09:00:00Z,a,azure,gpt-x,1000000,0\n", "2026-11,PTU,100,USD,azure\n")
    assert main(["report", "--usage", usage, "--prices", prices, "--shared", shared]) == 2
    (tmp_path / "shared.csv").write_text("month,label,amount,currency,provider\n2026-11,PTU,100,EUR,bedrock\n")
    assert main(["report", "--usage", usage, "--prices", prices, "--shared", shared]) == 2


def test_reconcile_adds_shared_costs_to_the_ledger(tmp_path):
    usage, prices, shared = _files(tmp_path, "2026-11-03T09:00:00Z,a,azure,gpt-x,1000000,0\n", "2026-11,PTU,100,EUR,azure\n")
    bill = tmp_path / "bill.csv"
    bill.write_text("ChargePeriodStart,BilledCost,BillingCurrency\n2026-11-01,102,EUR\n")
    args = ["reconcile", "--usage", usage, "--prices", prices, "--bill", str(bill)]
    assert main(args) == 1
    assert main([*args, "--shared", shared]) == 0
