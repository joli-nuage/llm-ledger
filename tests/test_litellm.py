import json
from decimal import Decimal

import pytest

from llm_ledger.adapters import from_litellm, load_litellm
from llm_ledger.ledger import Price, aggregate

PRICES = (
    "provider,model,input_per_mtok,output_per_mtok,cached_input_per_mtok,currency,valid_from\nazure,gpt-x,2,8,,EUR,2026-01-01\n"
)


def rec(**kw):
    base = {
        "request_id": "r1",
        "startTime": "2026-11-03T10:00:00Z",
        "model": "azure/gpt-x",
        "model_group": "gpt-x",
        "prompt_tokens": 1000,
        "completion_tokens": 200,
        "spend": 0.0012,
        "user": "alice",
        "team_id": "team-search",
        "request_tags": ["assistant"],
        "end_user": "",
        "metadata": {"user_api_key_team_alias": "search"},
    }
    base.update(kw)
    return base


def test_maps_a_spend_log_to_a_usage_record():
    u = from_litellm(rec())
    assert (u.timestamp, u.user, u.team, u.app, u.provider, u.model) == (
        "2026-11-03T10:00:00Z",
        "alice",
        "search",
        "assistant",
        "azure",
        "gpt-x",
    )
    assert (u.input_tokens, u.output_tokens, u.cached_input_tokens) == (1000, 200, 0)


def test_falls_back_when_aliases_tags_or_provider_prefix_are_missing():
    u = from_litellm(
        rec(
            model="claude-x",
            custom_llm_provider="bedrock",
            request_tags=[],
            metadata={},
            team_id=None,
            user=None,
            startTime=None,
            start_time="2026-11-04T09:00:00Z",
        )
    )
    assert (u.provider, u.model, u.team, u.user, u.app, u.timestamp) == (
        "bedrock",
        "claude-x",
        "unassigned",
        "unknown",
        "unknown",
        "2026-11-04T09:00:00Z",
    )


def test_metadata_and_tags_may_arrive_as_json_strings():
    u = from_litellm(rec(metadata=json.dumps({"user_api_key_team_alias": "legal"}), request_tags='["contracts"]'))
    assert (u.team, u.app) == ("legal", "contracts")


def test_loads_a_json_export_and_prices_it_with_your_own_price_book(tmp_path):
    p = tmp_path / "spend.json"
    p.write_text(json.dumps([rec(), rec(request_id="r2", prompt_tokens=3000, completion_tokens=0)]))
    usage = load_litellm(p)
    prices = [Price("azure", "gpt-x", Decimal(2), Decimal(8), None, "EUR", "2026-01-01")]
    r = aggregate(usage, prices, by="team")
    assert r.rows["search"].requests == 2
    assert r.total == Decimal("0.0096")  # (4000 x 2 + 200 x 8) / 1e6


def test_reads_json_lines_and_the_v2_wrapper(tmp_path):
    jl = tmp_path / "spend.jsonl"
    jl.write_text(json.dumps(rec()) + "\n" + json.dumps(rec(request_id="r2")) + "\n")
    v2 = tmp_path / "spend_v2.json"
    v2.write_text(json.dumps({"data": [rec()], "total": 1, "page": 1}))
    assert len(load_litellm(jl)) == 2
    assert len(load_litellm(v2)) == 1


def test_cli_reads_a_litellm_export(tmp_path, capsys):
    from llm_ledger.cli import main

    spend = tmp_path / "spend.json"
    spend.write_text(json.dumps([rec()]))
    prices = tmp_path / "prices.csv"
    prices.write_text(
        "provider,model,input_per_mtok,output_per_mtok,cached_input_per_mtok,currency,valid_from\n"
        "azure,gpt-x,2,8,,EUR,2026-01-01\n"
    )
    assert main(["report", "--usage", str(spend), "--prices", str(prices), "--format", "litellm"]) == 0
    assert "search" in capsys.readouterr().out


def test_cache_hits_are_skipped(tmp_path):
    p = tmp_path / "spend.json"
    p.write_text(json.dumps([rec(), rec(request_id="r2", cache_hit="True")]))
    assert len(load_litellm(p)) == 1


def test_keeps_the_model_prefix_when_it_names_another_provider():
    u = from_litellm(rec(model="meta-llama/Llama-3-70b", custom_llm_provider="together_ai"))
    assert (u.provider, u.model) == ("together_ai", "meta-llama/Llama-3-70b")
    u = from_litellm(rec(model="azure/gpt-x", custom_llm_provider="azure"))
    assert (u.provider, u.model) == ("azure", "gpt-x")


@pytest.mark.parametrize(
    "bad",
    [
        {"prompt_tokens": -5000},
        {"prompt_tokens": 12.5},
        {"prompt_tokens": "abc"},
        {"prompt_tokens": "inf"},
        {"startTime": None},
    ],
)
def test_rejects_invalid_records(bad):
    with pytest.raises(ValueError):
        from_litellm(rec(**bad))


def test_rejects_daily_summaries():
    with pytest.raises(ValueError, match="summarize=false"):
        from_litellm({"startTime": "2026-11-03", "spend": 1.2, "models": {"gpt-x": 1.2}})


@pytest.mark.parametrize("content", ["", '{"data": null}', '["x"]', json.dumps(rec()) + "\nnot json\n"])
def test_malformed_exports_give_a_clear_error(tmp_path, content):
    p = tmp_path / "spend.json"
    p.write_text(content)
    with pytest.raises(ValueError):
        load_litellm(p)


def test_cli_reports_total_currency_and_month(tmp_path, capsys):
    from llm_ledger.cli import main

    spend = tmp_path / "spend.json"
    spend.write_text(json.dumps([rec(), rec(request_id="r2", startTime="2026-10-30T10:00:00Z")]))
    prices = tmp_path / "prices.csv"
    prices.write_text(PRICES)
    assert main(["report", "--usage", str(spend), "--prices", str(prices), "--format", "litellm", "--month", "2026-11"]) == 0
    out = capsys.readouterr().out
    assert "cost EUR" in out
    assert out.strip().splitlines()[-1].split() == ["total", "0.00"]  # 1000 x 2 + 200 x 8 = 0.0036 EUR


def test_cli_turns_a_malformed_export_into_exit_code_2(tmp_path, capsys):
    from llm_ledger.cli import main

    spend = tmp_path / "spend.json"
    spend.write_text('{"data": null}')
    prices = tmp_path / "prices.csv"
    prices.write_text(PRICES)
    assert main(["report", "--usage", str(spend), "--prices", str(prices), "--format", "litellm"]) == 2
    assert "llm-ledger:" in capsys.readouterr().err
