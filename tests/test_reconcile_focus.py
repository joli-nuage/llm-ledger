import csv
import json
from decimal import Decimal

from llm_ledger.cli import main
from llm_ledger.focus import focus_rows
from llm_ledger.ledger import Price, Usage
from llm_ledger.reconcile import load_bill, reconcile

PRICES = [Price("azure", "gpt-x", Decimal(2), Decimal(8), None, "EUR", "2026-01-01")]


def u(day="2026-11-03", team="search", tokens=1_000_000):
    return Usage(f"{day}T09:00:00Z", "alice", team, "assistant", "azure", "gpt-x", tokens, 0)


def bill(tmp_path, rows, name="focus.csv"):
    p = tmp_path / name
    with p.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ChargePeriodStart", "BilledCost", "BillingCurrency", "ServiceName"])
        w.writerows(rows)
    return p


def test_reconcile_compares_the_ledger_with_the_bill_per_month(tmp_path):
    b = load_bill(
        bill(
            tmp_path,
            [
                ["2026-11-01T00:00:00Z", "3.00", "EUR", "Azure OpenAI"],
                ["2026-11-15T00:00:00Z", "1.10", "EUR", "Azure OpenAI"],
                ["2026-11-15T00:00:00Z", "50", "EUR", "Virtual Machines"],
            ],
        ),
        service="openai",
    )
    [line] = reconcile([u(), u(day="2026-11-20")], PRICES, b)
    assert (line.month, line.ledger, line.bill) == ("2026-11", Decimal(4), Decimal("4.10"))
    assert line.gap_percent == Decimal("-2.44")  # the ledger sees 2.44 % less than the bill


def test_reconcile_cli_exits_1_beyond_the_tolerance(tmp_path, capsys):
    usage = tmp_path / "usage.jsonl"
    usage.write_text(
        json.dumps(
            {
                "timestamp": "2026-11-03T09:00:00Z",
                "team": "search",
                "provider": "azure",
                "model": "gpt-x",
                "input_tokens": 1_000_000,
                "output_tokens": 0,
            }
        )
        + "\n"
    )
    prices = tmp_path / "prices.csv"
    prices.write_text(
        "provider,model,input_per_mtok,output_per_mtok,cached_input_per_mtok,currency,valid_from\n"
        "azure,gpt-x,2,8,,EUR,2026-01-01\n"
    )
    b = bill(tmp_path, [["2026-11-01", "2.03", "EUR", "Azure OpenAI"]])
    args = ["reconcile", "--usage", str(usage), "--prices", str(prices), "--bill", str(b)]
    assert main(args) == 0  # 1.5 % gap, within 2 %
    b2 = bill(tmp_path, [["2026-11-01", "2.50", "EUR", "Azure OpenAI"]], "focus2.csv")
    assert main(["reconcile", "--usage", str(usage), "--prices", str(prices), "--bill", str(b2)]) == 1
    out = capsys.readouterr().out
    assert "2026-11" in out and "-20.00 %" in out


def test_reconcile_refuses_a_bill_in_another_currency(tmp_path):
    b = load_bill(bill(tmp_path, [["2026-11-01", "2", "USD", "Azure OpenAI"]]))
    try:
        reconcile([u()], PRICES, b)
    except ValueError as e:
        assert "USD" in str(e)
    else:
        raise AssertionError("expected a currency error")


def test_focus_rows_one_per_month_key_provider_and_model():
    rows = focus_rows([u(), u(team="legal"), u(day="2026-12-01")], PRICES, by="team")
    assert len(rows) == 3
    first = rows[0]
    assert first["ChargePeriodStart"] == "2026-11-01T00:00:00Z"
    assert first["ChargePeriodEnd"] == "2026-12-01T00:00:00Z"
    assert first["BillingCurrency"] == "EUR"
    assert first["EffectiveCost"] == "2.00"
    assert first["ConsumedQuantity"] == "1000000"
    assert first["ConsumedUnit"] == "Tokens"
    assert json.loads(first["Tags"]) == {"team": "legal"} or json.loads(first["Tags"]) == {"team": "search"}
    assert rows[-1]["ChargePeriodEnd"] == "2027-01-01T00:00:00Z"


def test_report_cli_writes_a_focus_file(tmp_path):
    usage = tmp_path / "usage.jsonl"
    usage.write_text(
        json.dumps(
            {
                "timestamp": "2026-11-03T09:00:00Z",
                "team": "search",
                "provider": "azure",
                "model": "gpt-x",
                "input_tokens": 1000,
                "output_tokens": 0,
            }
        )
        + "\n"
    )
    prices = tmp_path / "prices.csv"
    prices.write_text(
        "provider,model,input_per_mtok,output_per_mtok,cached_input_per_mtok,currency,valid_from\n"
        "azure,gpt-x,2,8,,EUR,2026-01-01\n"
    )
    out = tmp_path / "focus_out.csv"
    assert main(["report", "--usage", str(usage), "--prices", str(prices), "--focus", str(out)]) == 0
    rows = list(csv.DictReader(out.open()))
    assert rows[0]["x_AllocationKey"] == "team" and rows[0]["x_AllocationValue"] == "search"


def test_report_cli_reads_otel_and_bedrock(tmp_path):
    bed = tmp_path / "bedrock.jsonl"
    bed.write_text(
        json.dumps(
            {
                "timestamp": "2026-11-03T12:00:00Z",
                "modelId": "m",
                "requestMetadata": {"team": "t"},
                "input": {"inputTokenCount": 1000},
                "output": {"outputTokenCount": 0},
            }
        )
        + "\n"
    )
    prices = tmp_path / "prices.csv"
    prices.write_text(
        "provider,model,input_per_mtok,output_per_mtok,cached_input_per_mtok,currency,valid_from\nbedrock,m,2,8,,EUR,2026-01-01\n"
    )
    assert main(["report", "--usage", str(bed), "--prices", str(prices), "--format", "bedrock"]) == 0


def test_reconcile_leaves_out_taxes_and_credits(tmp_path):
    p = tmp_path / "focus.csv"
    p.write_text(
        "ChargePeriodStart,BilledCost,EffectiveCost,BillingCurrency,ServiceName,ChargeCategory\n"
        "2026-11-01,2.01,2.01,EUR,Azure OpenAI,Usage\n"
        "2026-11-01,0.40,0.40,EUR,Azure OpenAI,Tax\n"
        "2026-11-01,-1.00,-1.00,EUR,Azure OpenAI,Credit\n"
    )
    [g] = reconcile([u(tokens=1_000_000)], PRICES, load_bill(p))
    assert g.bill == Decimal("2.01")


def test_reconcile_month_and_cost_column(tmp_path):
    p = tmp_path / "focus.csv"
    p.write_text("ChargePeriodStart,BilledCost,EffectiveCost,BillingCurrency\n2026-10-01,9,9,EUR\n2026-11-01,5,2,EUR\n")
    [g] = reconcile([u(), u(day="2026-10-02")], PRICES, load_bill(p, cost_column="EffectiveCost"), month="2026-11")
    assert (g.month, g.bill, g.gap_percent) == ("2026-11", Decimal(2), Decimal("0.00"))


def test_reconcile_refuses_a_negative_tolerance(tmp_path, capsys):
    usage = tmp_path / "usage.jsonl"
    usage.write_text(json.dumps({"timestamp": "2026-11-03T09:00:00Z", "provider": "azure", "model": "gpt-x"}) + "\n")
    prices = tmp_path / "prices.csv"
    prices.write_text(
        "provider,model,input_per_mtok,output_per_mtok,cached_input_per_mtok,currency,valid_from\n"
        "azure,gpt-x,2,8,,EUR,2026-01-01\n"
    )
    b = bill(tmp_path, [["2026-11-01", "0", "EUR", "x"]])
    args = ["reconcile", "--usage", str(usage), "--prices", str(prices), "--bill", str(b), "--tolerance", "-1"]
    assert main(args) == 2


def test_a_focus_file_can_be_read_back_as_a_bill(tmp_path):
    out = tmp_path / "focus_out.csv"
    with out.open("w", newline="") as f:
        from llm_ledger.focus import COLUMNS

        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(focus_rows([u()], PRICES))
    [g] = reconcile([u()], PRICES, load_bill(out))
    assert g.gap_percent == Decimal("0.00")
