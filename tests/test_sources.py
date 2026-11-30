import json
from pathlib import Path

import pytest

from llm_ledger.cli import load_sources, main, parse_source

DEMO = Path(__file__).parent.parent / "examples" / "demo"


def test_a_source_names_its_format_before_a_colon():
    assert parse_source("litellm:spend.json", "native") == ("litellm", Path("spend.json"))
    assert parse_source("usage.csv", "native") == ("native", Path("usage.csv"))
    # a colon that is not a known format stays in the path
    assert parse_source("C:/data/usage.csv", "native") == ("native", Path("C:/data/usage.csv"))


def test_several_sources_make_one_ledger(tmp_path):
    native = tmp_path / "u.csv"
    native.write_text("timestamp,team,provider,model,input_tokens,output_tokens\n2026-11-03T09:00:00Z,a,azure,m,10,0\n")
    bedrock = tmp_path / "b.jsonl"
    bedrock.write_text(
        json.dumps(
            {
                "timestamp": "2026-11-03T10:00:00Z",
                "modelId": "m2",
                "requestMetadata": {"team": "b"},
                "input": {"inputTokenCount": 5},
                "output": {"outputTokenCount": 0},
            }
        )
        + "\n"
    )
    records = load_sources([str(native), f"bedrock:{bedrock}"], "native")
    assert [(u.provider, u.team) for u in records] == [("azure", "a"), ("bedrock", "b")]


def test_an_unknown_file_names_its_source_in_the_error(tmp_path, capsys):
    prices = tmp_path / "p.csv"
    prices.write_text("provider,model,input_per_mtok,output_per_mtok,cached_input_per_mtok,currency,valid_from\n")
    assert main(["report", "--usage", f"otel:{tmp_path / 'missing.json'}", "--prices", str(prices)]) == 2
    assert "missing.json" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["report", "reconcile"])
def test_the_demo_runs_from_three_gateways_to_the_bill(command, capsys):
    args = [
        command,
        "--usage",
        f"litellm:{DEMO / 'litellm-spend-logs.json'}",
        "--usage",
        f"otel:{DEMO / 'azure-ai-gateway-metrics.jsonl'}",
        "--usage",
        f"bedrock:{DEMO / 'bedrock-invocations.jsonl'}",
        "--prices",
        str(DEMO / "prices.csv"),
        "--shared",
        str(DEMO / "shared.csv"),
    ]
    if command == "reconcile":
        args += ["--bill", str(DEMO / "focus-bill.csv")]
    assert main(args) == 0
    out = capsys.readouterr().out
    # the figures the README shows
    if command == "report":
        assert all(x in out for x in ("96.62", "28.18", "10.80", "2.70", "138.30"))
    else:
        assert "138.30" in out and "139.30" in out and "-0.72 %" in out


def test_a_bad_source_is_named_in_the_error(tmp_path, capsys):
    prices = DEMO / "prices.csv"
    wrong = f"bedrock:{DEMO / 'litellm-spend-logs.json'}"
    assert main(["report", "--usage", wrong, "--prices", str(prices)]) == 2
    assert "litellm-spend-logs.json" in capsys.readouterr().err


@pytest.mark.parametrize("spec", ["otlp:x.jsonl", "litellm:"])
def test_a_misspelled_format_or_a_missing_path_is_refused(spec):
    with pytest.raises(ValueError):
        parse_source(spec, "native")
