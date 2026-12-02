import json

import pytest

from llm_ledger.bedrock import from_bedrock
from llm_ledger.budget import load_budgets
from llm_ledger.cli import main
from llm_ledger.ledger import Usage, aggregate, load_prices
from llm_ledger.otel import _usage

PRICES = "provider,model,input_per_mtok,output_per_mtok,cached_input_per_mtok,currency,valid_from\nazure,m,1,0,,EUR,2026-01-01\n"
USAGE = (
    "timestamp,team,agent,provider,model,input_tokens,output_tokens\n"
    "2026-11-03T09:00:00Z,search,triage,azure,m,1000000,0\n"
    "2026-11-04T09:00:00Z,search,triage,azure,m,500000,0\n"
    "2026-11-05T09:00:00Z,legal,,azure,m,200000,0\n"
    "2026-12-01T09:00:00Z,legal,,azure,m,9000000,0\n"
)


@pytest.fixture
def files(tmp_path):
    (tmp_path / "p.csv").write_text(PRICES)
    (tmp_path / "u.csv").write_text(USAGE)
    return tmp_path


# --- the agent dimension (criterion 12)


def test_native_records_carry_an_agent_and_default_to_unknown():
    u = Usage.from_record({"timestamp": "2026-11-03", "provider": "azure", "model": "m", "agent": " triage "})
    assert u.agent == "triage"
    assert Usage.from_record({"timestamp": "2026-11-03", "provider": "azure", "model": "m"}).agent == "unknown"


def test_report_by_agent(files):
    records = [Usage.from_record(r) for r in __import__("csv").DictReader(USAGE.splitlines())]
    report = aggregate(records, load_prices(files / "p.csv"), by="agent", month="2026-11")
    assert {k: str(v.cost) for k, v in report.rows.items()} == {"triage": "1.5", "unknown": "0.2"}


def test_otel_reads_the_genai_agent_name_then_its_id():
    a = {"gen_ai.provider.name": "azure", "gen_ai.request.model": "m"}
    assert _usage({**a, "gen_ai.agent.name": "triage", "gen_ai.agent.id": "ag-1"}, "2026-11-03", 1, 1).agent == "triage"
    assert _usage({**a, "gen_ai.agent.id": "ag-1"}, "2026-11-03", 1, 1).agent == "ag-1"
    assert _usage(a, "2026-11-03", 1, 1).agent == "unknown"


def test_bedrock_reads_the_agent_from_request_metadata():
    r = {
        "timestamp": "2026-11-03T10:00:00Z",
        "modelId": "m",
        "requestMetadata": {"team": "b", "agent": "triage"},
        "input": {"inputTokenCount": 5},
        "output": {"outputTokenCount": 0},
    }
    assert from_bedrock(r).agent == "triage"
    del r["requestMetadata"]["agent"]
    assert from_bedrock(r).agent == "unknown"


def test_cli_report_by_agent(files, capsys):
    code = main(
        ["report", "--usage", str(files / "u.csv"), "--prices", str(files / "p.csv"), "--by", "agent", "--month", "2026-11"]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith("agent")
    assert "triage" in out


# --- budgets across every gateway (criterion 13)


def write_budgets(tmp_path, text):
    p = tmp_path / "budgets.csv"
    p.write_text(text)
    return p


def test_budgets_are_read_in_decimal_and_refuse_a_bad_line(tmp_path):
    b = load_budgets(write_budgets(tmp_path, "by,name,amount,currency\nteam,search,2.50,eur\n"))
    assert [(x.by, x.name, str(x.amount), x.currency) for x in b] == [("team", "search", "2.50", "EUR")]
    with pytest.raises(ValueError, match="negative"):
        load_budgets(write_budgets(tmp_path, "by,name,amount,currency\nteam,search,-1,EUR\n"))
    with pytest.raises(ValueError, match="cannot group by"):
        load_budgets(write_budgets(tmp_path, "by,name,amount,currency\ncolor,blue,1,EUR\n"))
    with pytest.raises(ValueError, match="twice"):
        load_budgets(write_budgets(tmp_path, "by,name,amount,currency\nteam,a,1,EUR\nteam,a,2,EUR\n"))


def test_budget_flags_near_and_over_and_exits_1(files, capsys):
    budgets = write_budgets(files, "by,name,amount,currency\nteam,search,1.60,EUR\nteam,legal,0.10,EUR\nteam,risk,5,EUR\n")
    code = main(
        [
            "budget",
            "--usage",
            str(files / "u.csv"),
            "--prices",
            str(files / "p.csv"),
            "--budgets",
            str(budgets),
            "--month",
            "2026-11",
        ]
    )
    out = capsys.readouterr().out
    lines = {line.split()[0]: line for line in out.splitlines()[1:] if line.strip()}
    assert code == 1
    assert "1.50" in lines["search"] and "93.75 %" in lines["search"] and "near" in lines["search"]
    assert "0.20" in lines["legal"] and "200.00 %" in lines["legal"] and "OVER" in lines["legal"]
    assert "0.00" in lines["risk"] and "ok" in lines["risk"]


def test_budget_within_limits_exits_0_and_lists_groups_without_a_budget(files, capsys):
    budgets = write_budgets(files, "by,name,amount,currency\nteam,search,10,EUR\n")
    code = main(
        [
            "budget",
            "--usage",
            str(files / "u.csv"),
            "--prices",
            str(files / "p.csv"),
            "--budgets",
            str(budgets),
            "--month",
            "2026-11",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "no budget: team legal 0.20 EUR" in out


def test_budget_only_uses_the_month_asked(files, capsys):
    budgets = write_budgets(files, "by,name,amount,currency\nteam,legal,1,EUR\n")
    code = main(
        [
            "budget",
            "--usage",
            str(files / "u.csv"),
            "--prices",
            str(files / "p.csv"),
            "--budgets",
            str(budgets),
            "--month",
            "2026-11",
        ]
    )
    assert code == 0  # the 9 EUR of December do not count against November


def test_budget_by_agent(files, capsys):
    budgets = write_budgets(files, "by,name,amount,currency\nagent,triage,1,EUR\n")
    code = main(
        [
            "budget",
            "--usage",
            str(files / "u.csv"),
            "--prices",
            str(files / "p.csv"),
            "--budgets",
            str(budgets),
            "--month",
            "2026-11",
        ]
    )
    assert code == 1
    assert "triage" in capsys.readouterr().out


def test_budget_refuses_another_currency(files, capsys):
    budgets = write_budgets(files, "by,name,amount,currency\nteam,search,10,USD\n")
    code = main(
        [
            "budget",
            "--usage",
            str(files / "u.csv"),
            "--prices",
            str(files / "p.csv"),
            "--budgets",
            str(budgets),
            "--month",
            "2026-11",
        ]
    )
    assert code == 2
    assert "USD" in capsys.readouterr().err


def test_budget_with_unpriced_usage_cannot_say_ok(files, capsys):
    (files / "u.csv").write_text(USAGE + "2026-11-06T09:00:00Z,search,,azure,unknown-model,1,0\n")
    budgets = write_budgets(files, "by,name,amount,currency\nteam,search,10,EUR\n")
    code = main(
        [
            "budget",
            "--usage",
            str(files / "u.csv"),
            "--prices",
            str(files / "p.csv"),
            "--budgets",
            str(budgets),
            "--month",
            "2026-11",
        ]
    )
    assert code == 1
    assert "unpriced" in capsys.readouterr().err


def test_budget_includes_shared_costs(files, capsys):
    (files / "s.csv").write_text("month,label,amount,currency,provider\n2026-11,PTU,3.40,EUR,\n")
    budgets = write_budgets(files, "by,name,amount,currency\nteam,legal,0.50,EUR\n")
    code = main(
        ["budget", "--usage", str(files / "u.csv"), "--prices", str(files / "p.csv"), "--budgets", str(budgets)]
        + ["--month", "2026-11", "--shared", str(files / "s.csv")]
    )
    out = capsys.readouterr().out
    # legal carries 0.2 / 1.7 of the 3.40 shared: 0.40, so 0.60 in all, over 0.50
    assert code == 1
    assert "0.60" in out


def test_budget_needs_a_month(files, capsys):
    budgets = write_budgets(files, "by,name,amount,currency\nteam,search,10,EUR\n")
    with pytest.raises(SystemExit):
        main(["budget", "--usage", str(files / "u.csv"), "--prices", str(files / "p.csv"), "--budgets", str(budgets)])


def test_json_budget_file(tmp_path):
    p = tmp_path / "b.jsonl"
    p.write_text(json.dumps({"by": "team", "name": "a", "amount": "3", "currency": "EUR"}) + "\n")
    assert load_budgets(p)[0].amount == 3


# --- edge cases (tester): what should break the budget command and the agent dimension


def run_budget(files, budget_text, *extra, budget_name="budgets.csv", usage=None, encoding="utf-8"):
    p = files / budget_name
    p.write_bytes(budget_text.encode(encoding)) if isinstance(budget_text, str) else p.write_bytes(budget_text)
    u = usage or str(files / "u.csv")
    return main(["budget", "--usage", u, "--prices", str(files / "p.csv"), "--budgets", str(p), "--month", "2026-11", *extra])


UNPRICED_LINE = "2026-11-06T09:00:00Z,search,,azure,unknown-model,1,0\n"


@pytest.mark.parametrize("text", ["by,name,amount,currency\n", "", "\n\n"])
def test_empty_budget_file_with_unpriced_usage_never_exits_0(files, capsys, text):
    # criterion 13: an unpriced record cannot end in "all is well", whatever the budget file holds
    (files / "u.csv").write_text(USAGE + UNPRICED_LINE)
    code = run_budget(files, text)
    assert code != 0
    assert "llm-ledger:" in capsys.readouterr().err or code == 1


def test_empty_budget_file_does_not_silently_say_all_is_well(files, capsys):
    # criterion 13: "lists the spending that has no budget"; with no budget at all, 1.70 EUR of November has none
    code = run_budget(files, "by,name,amount,currency\n")
    out = capsys.readouterr()
    assert code != 0 or "no budget" in out.out or "no budget" in out.err


def test_zero_budget_with_no_spending_is_ok_and_shows_no_percent(files, capsys):
    code = run_budget(files, "by,name,amount,currency\nteam,risk,0,EUR\n")
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("risk"))
    assert code == 0
    assert line.split()[-2:] == ["-", "ok"]


def test_zero_budget_with_spending_is_over(files, capsys):
    code = run_budget(files, "by,name,amount,currency\nteam,legal,0,EUR\n")
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("legal"))
    assert code == 1
    assert line.endswith("OVER")


def test_a_negative_zero_budget_is_not_shown_as_minus_zero(files, capsys):
    run_budget(files, "by,name,amount,currency\nteam,risk,-0,EUR\n")
    assert "-0.00" not in capsys.readouterr().out


def test_spending_exactly_at_the_budget_is_near_not_over(files, capsys):
    code = run_budget(files, "by,name,amount,currency\nteam,search,1.50,EUR\n")
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("search"))
    assert code == 0
    assert "100.00 %" in line and line.endswith("near")


def test_exactly_80_percent_is_near(files, capsys):
    run_budget(files, "by,name,amount,currency\nteam,legal,0.25,EUR\n")
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("legal"))
    assert "80.00 %" in line and line.endswith("near")


def test_the_check_is_made_to_the_cent_like_the_bill(files, capsys):
    # decision of 2026-12-02: spending is rounded to the cent before the check, as finance reads it;
    # 0.79995 EUR shows and counts as 0.80, so 80 % and near
    (files / "u.csv").write_text("timestamp,team,provider,model,input_tokens,output_tokens\n2026-11-03,a,azure,m,799950,0\n")
    run_budget(files, "by,name,amount,currency\nteam,a,1,EUR\n")
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("a "))
    assert "80.00 %" in line and line.endswith("near"), line


def test_a_tenth_of_a_cent_over_rounds_to_the_budget_and_a_cent_over_is_over(files, capsys):
    (files / "u.csv").write_text("timestamp,team,provider,model,input_tokens,output_tokens\n2026-11-03,a,azure,m,1001000,0\n")
    assert run_budget(files, "by,name,amount,currency\nteam,a,1.00,EUR\n") == 0
    assert capsys.readouterr().out.splitlines()[1].endswith("near")
    (files / "u.csv").write_text("timestamp,team,provider,model,input_tokens,output_tokens\n2026-11-03,a,azure,m,1010000,0\n")
    assert run_budget(files, "by,name,amount,currency\nteam,a,1.00,EUR\n") == 1
    assert capsys.readouterr().out.splitlines()[1].endswith("OVER")


def test_mixed_by_checks_each_dimension_on_its_own(files, capsys):
    code = run_budget(files, "by,name,amount,currency\nteam,search,10,EUR\nagent,triage,1,EUR\nagent,unknown,1,EUR\n")
    lines = [x.split() for x in capsys.readouterr().out.splitlines()[1:4]]
    assert code == 1  # triage spent 1.50 of 1
    assert lines[0][:3] == ["search", "team", "1.50"]
    assert lines[1][:3] == ["triage", "agent", "1.50"] and lines[1][-1] == "OVER"
    assert lines[2][:3] == ["unknown", "agent", "0.20"]


def test_mixed_by_says_which_dimension_has_no_budget(files, capsys):
    # with team and agent budgets, "no budget: legal 0.20 EUR, unknown 0.20 EUR" does not say legal is a team
    # and unknown an agent; a team and an agent with the same name would be indistinguishable
    run_budget(files, "by,name,amount,currency\nteam,search,10,EUR\nagent,triage,10,EUR\n")
    out = capsys.readouterr().out
    loose = next(x for x in out.splitlines() if x.startswith("no budget"))
    assert "team legal" in loose or "legal (team)" in loose, loose


def test_month_without_usage_is_ok_with_zero_spent(files, capsys):
    code = main(
        ["budget", "--usage", str(files / "u.csv"), "--prices", str(files / "p.csv")]
        + ["--budgets", str(write_budgets(files, "by,name,amount,currency\nteam,search,5,EUR\n")), "--month", "2027-01"]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert out.splitlines()[1].split()[:3] == ["search", "team", "0.00"]


def test_month_without_usage_still_refuses_budgets_in_two_currencies(files, capsys):
    budgets = write_budgets(files, "by,name,amount,currency\nteam,search,5,EUR\nteam,legal,5,USD\n")
    code = main(
        ["budget", "--usage", str(files / "u.csv"), "--prices", str(files / "p.csv")]
        + ["--budgets", str(budgets), "--month", "2027-01"]
    )
    assert code == 2


def test_month_without_usage_refuses_a_budget_in_another_currency_than_the_price_book(files, capsys):
    budgets = write_budgets(files, "by,name,amount,currency\nteam,search,5,USD\n")
    code = main(
        ["budget", "--usage", str(files / "u.csv"), "--prices", str(files / "p.csv")]
        + ["--budgets", str(budgets), "--month", "2027-01"]
    )
    assert code == 2


def test_month_without_usage_but_a_shared_cost_is_refused(files, capsys):
    (files / "s.csv").write_text("month,label,amount,currency,provider\n2027-01,PTU,3,EUR,\n")
    budgets = write_budgets(files, "by,name,amount,currency\nteam,search,5,EUR\n")
    code = main(
        ["budget", "--usage", str(files / "u.csv"), "--prices", str(files / "p.csv"), "--budgets", str(budgets)]
        + ["--month", "2027-01", "--shared", str(files / "s.csv")]
    )
    assert code == 2
    assert "PTU" in capsys.readouterr().err


@pytest.mark.parametrize("month", ["2026-13", "2026-1", "26-11", "2026/11", ""])
def test_budget_refuses_a_bad_month(files, capsys, month):
    budgets = write_budgets(files, "by,name,amount,currency\nteam,search,5,EUR\n")
    code = main(
        ["budget", "--usage", str(files / "u.csv"), "--prices", str(files / "p.csv"), "--budgets", str(budgets)]
        + ["--month", month]
    )
    assert code == 2


def test_february_29_counts_in_february(files, capsys):
    (files / "p.csv").write_text(PRICES.replace("2026-01-01", "2028-01-01"))
    (files / "u.csv").write_text(
        "timestamp,team,provider,model,input_tokens,output_tokens\n2028-02-29T23:59:59Z,a,azure,m,2000000,0\n"
    )
    budgets = write_budgets(files, "by,name,amount,currency\nteam,a,1,EUR\n")
    code = main(
        ["budget", "--usage", str(files / "u.csv"), "--prices", str(files / "p.csv"), "--budgets", str(budgets)]
        + ["--month", "2028-02"]
    )
    assert code == 1
    assert "200.00 %" in capsys.readouterr().out


def test_group_names_with_spaces_and_accents_match_the_usage(files, capsys):
    (files / "u.csv").write_text(
        "timestamp,team,agent,provider,model,input_tokens,output_tokens\n"
        '2026-11-03,équipe données,"agent de tri",azure,m,1000000,0\n'
    )
    code = run_budget(files, 'by,name,amount,currency\nteam, équipe données ,0.50,EUR\nagent,"agent de tri",2,EUR\n')
    out = capsys.readouterr().out
    assert code == 1
    assert "no budget" not in out
    team = next(x for x in out.splitlines() if x.startswith("équipe données"))
    agent = next(x for x in out.splitlines() if x.startswith("agent de tri"))
    assert team.endswith("OVER") and "1.00" in team
    assert agent.endswith("ok") and "50.00 %" in agent


def test_budget_name_with_a_comma_in_a_quoted_csv_field(files, capsys):
    (files / "u.csv").write_text(
        'timestamp,team,provider,model,input_tokens,output_tokens\n2026-11-03,"R&D, Paris",azure,m,1000000,0\n'
    )
    code = run_budget(files, 'by,name,amount,currency\nteam,"R&D, Paris",2,EUR\n')
    assert code == 0
    assert "R&D, Paris" in capsys.readouterr().out


def test_budget_names_are_trimmed_so_a_padded_duplicate_is_still_a_duplicate(tmp_path):
    with pytest.raises(ValueError, match="twice"):
        load_budgets(write_budgets(tmp_path, "by,name,amount,currency\nteam,a,1,EUR\nteam, a ,2,EUR\n"))


def test_same_name_in_two_dimensions_is_not_a_duplicate(tmp_path):
    b = load_budgets(write_budgets(tmp_path, "by,name,amount,currency\nteam,triage,1,EUR\nagent,triage,2,EUR\n"))
    assert [(x.by, x.name) for x in b] == [("team", "triage"), ("agent", "triage")]


@pytest.mark.parametrize("cur", ["eur", " Eur ", "EUR"])
def test_currency_in_lower_case_or_padded_matches_a_lower_case_price_book(files, capsys, cur):
    (files / "p.csv").write_text(PRICES.replace(",EUR,", ",eur,"))
    code = run_budget(files, f"by,name,amount,currency\nteam,search,10,{cur}\n")
    assert code == 0


@pytest.mark.parametrize("amount", ["", "abc", "1,5", "NaN", "Infinity", "-Infinity", "sNaN"])
def test_a_budget_amount_that_is_not_a_finite_number_is_refused(tmp_path, amount):
    with pytest.raises(ValueError, match="not a number"):
        load_budgets(write_budgets(tmp_path, f'by,name,amount,currency\nteam,a,"{amount}",EUR\n'))


def test_a_missing_amount_or_currency_column_is_refused(tmp_path):
    with pytest.raises(ValueError, match="not a number"):
        load_budgets(write_budgets(tmp_path, "by,name,currency\nteam,a,EUR\n"))
    with pytest.raises(ValueError, match="no currency"):
        load_budgets(write_budgets(tmp_path, "by,name,amount\nteam,a,1\n"))


def test_a_budget_with_many_decimals_keeps_decimal_precision(files, capsys):
    code = run_budget(files, "by,name,amount,currency\nteam,legal,0.2000000000000000001,EUR\n")
    legal = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("legal"))
    assert code == 0
    assert "100.00 %" in legal and legal.endswith("near")  # 0.2 of 0.2000...01: not over


@pytest.mark.parametrize("amount", ["1e25", "1e26", "1e30"])
def test_a_huge_budget_is_shown_or_cleanly_refused_never_a_traceback(files, capsys, amount):
    # money() quantizes to the cent: beyond 28 significant digits, decimal.InvalidOperation (not a ValueError)
    code = run_budget(files, f"by,name,amount,currency\nteam,search,{amount},EUR\n")
    assert code in (0, 2)


def test_json_lines_budgets_with_numbers_and_blank_lines(tmp_path):
    p = tmp_path / "b.jsonl"
    p.write_text(
        json.dumps({"by": "agent", "name": "triage", "amount": 0.1, "currency": "eur"})
        + "\n\n"
        + json.dumps({"by": "team", "name": 42, "amount": 7, "currency": "EUR"})
        + "\n"
    )
    b = load_budgets(p)
    assert [(x.by, x.name, x.amount, x.currency) for x in b] == [
        ("agent", "triage", __import__("decimal").Decimal("0.1"), "EUR"),
        ("team", "42", 7, "EUR"),
    ]


@pytest.mark.parametrize("amount", [None, True, [], {}])
def test_json_lines_budget_with_a_non_numeric_amount_is_refused(tmp_path, amount):
    p = tmp_path / "b.jsonl"
    p.write_text(json.dumps({"by": "team", "name": "a", "amount": amount, "currency": "EUR"}) + "\n")
    with pytest.raises(ValueError):
        load_budgets(p)


def test_json_lines_budget_error_names_the_right_line(tmp_path):
    # JSON Lines has no header: the first record is line 1, not line 2
    p = tmp_path / "b.jsonl"
    p.write_text(json.dumps({"by": "colour", "name": "a", "amount": 1, "currency": "EUR"}) + "\n")
    with pytest.raises(ValueError, match=r"(line|budget) 1:"):
        load_budgets(p)


def test_json_lines_budget_that_is_not_an_object_is_a_clean_error(files, capsys):
    code = run_budget(files, "[1, 2]\n", budget_name="b.jsonl")
    assert code == 2
    assert "llm-ledger:" in capsys.readouterr().err


def test_invalid_json_lines_budget_is_a_clean_error(files, capsys):
    code = run_budget(files, '{"by": "team",\n', budget_name="b.jsonl")
    assert code == 2


def test_budget_file_saved_by_excel_with_a_bom_is_read(files, capsys):
    code = run_budget(files, "﻿by,name,amount,currency\nteam,search,10,EUR\n")
    assert code == 0


def test_budget_file_in_latin_1_is_a_clean_error(files, capsys):
    code = run_budget(files, "by,name,amount,currency\nteam,équipe,10,EUR\n", encoding="latin-1")
    assert code == 2
    assert "llm-ledger:" in capsys.readouterr().err


def test_missing_budget_file_is_a_clean_error(files, capsys):
    code = main(
        ["budget", "--usage", str(files / "u.csv"), "--prices", str(files / "p.csv")]
        + ["--budgets", str(files / "nope.csv"), "--month", "2026-11"]
    )
    assert code == 2


def test_unpriced_in_another_month_does_not_fail_this_month(files, capsys):
    (files / "u.csv").write_text(USAGE + "2026-10-06T09:00:00Z,search,,azure,unknown-model,1,0\n")
    code = run_budget(files, "by,name,amount,currency\nteam,search,10,EUR\n")
    assert code == 0
    assert "unpriced" not in capsys.readouterr().err


def test_unpriced_is_reported_once_and_exits_1_even_with_two_dimensions(files, capsys):
    (files / "u.csv").write_text(USAGE + UNPRICED_LINE)
    code = run_budget(files, "by,name,amount,currency\nteam,search,10,EUR\nagent,triage,10,EUR\n")
    err = capsys.readouterr().err
    assert code == 1
    assert err.count("unpriced") == 1 and "1 records" in err


def test_shared_cost_split_by_agent(files, capsys):
    # triage 1.50, unknown 0.20 of 1.70: 1.00 shared gives 0.88 and 0.12
    (files / "s.csv").write_text("month,label,amount,currency,provider\n2026-11,PTU,1.00,EUR,azure\n")
    code = run_budget(
        files, "by,name,amount,currency\nagent,triage,2.38,EUR\nagent,unknown,1,EUR\n", "--shared", str(files / "s.csv")
    )
    lines = {x.split()[0]: x for x in capsys.readouterr().out.splitlines()[1:3]}
    assert code == 0
    assert "2.38" in lines["triage"] and "100.00 %" in lines["triage"]
    assert "0.32" in lines["unknown"]


def test_shared_cost_on_a_provider_without_usage_is_refused(files, capsys):
    (files / "s.csv").write_text("month,label,amount,currency,provider\n2026-11,PTU,1,EUR,bedrock\n")
    code = run_budget(files, "by,name,amount,currency\nteam,search,10,EUR\n", "--shared", str(files / "s.csv"))
    assert code == 2


def test_shared_cost_in_another_currency_is_refused(files, capsys):
    (files / "s.csv").write_text("month,label,amount,currency,provider\n2026-11,PTU,1,usd,\n")
    code = run_budget(files, "by,name,amount,currency\nteam,search,10,EUR\n", "--shared", str(files / "s.csv"))
    assert code == 2
    assert "USD" in capsys.readouterr().err


def test_shared_cost_of_another_month_is_ignored(files, capsys):
    (files / "s.csv").write_text("month,label,amount,currency,provider\n2026-12,PTU,100,EUR,\n")
    code = run_budget(files, "by,name,amount,currency\nteam,search,10,EUR\n", "--shared", str(files / "s.csv"))
    out = capsys.readouterr().out
    assert code == 0
    assert "PTU" not in out


def test_shared_cost_does_not_go_to_a_group_without_priced_spending(files, capsys):
    (files / "s.csv").write_text("month,label,amount,currency,provider\n2026-11,PTU,1.70,EUR,\n")
    code = run_budget(files, "by,name,amount,currency\nteam,risk,0,EUR\n", "--shared", str(files / "s.csv"))
    out = capsys.readouterr().out
    assert code == 0
    assert out.splitlines()[1].split()[2] == "0.00"
    assert "search 3.00 EUR" in out and "legal 0.40 EUR" in out


def test_agent_across_native_otel_and_bedrock_in_one_budget(files, capsys, tmp_path):
    (files / "p.csv").write_text(PRICES + "bedrock,m,1,0,,EUR,2026-01-01\n")
    otel = {
        "resourceSpans": [
            {
                "resource": {"attributes": []},
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "startTimeUnixNano": "1793696400000000000",
                                "attributes": [
                                    {"key": "gen_ai.provider.name", "value": {"stringValue": "azure"}},
                                    {"key": "gen_ai.request.model", "value": {"stringValue": "m"}},
                                    {"key": "gen_ai.agent.name", "value": {"stringValue": "triage"}},
                                    {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "1000000"}},
                                    {"key": "gen_ai.usage.output_tokens", "value": {"intValue": "0"}},
                                ],
                            }
                        ]
                    }
                ],
            }
        ]
    }
    (files / "o.json").write_text(json.dumps(otel))
    bedrock = {
        "timestamp": "2026-11-03T10:00:00Z",
        "modelId": "m",
        "requestMetadata": {"agent": "triage"},
        "input": {"inputTokenCount": 1000000},
        "output": {"outputTokenCount": 0},
    }
    (files / "b.jsonl").write_text(json.dumps(bedrock) + "\n")
    budgets = write_budgets(files, "by,name,amount,currency\nagent,triage,4,EUR\n")
    code = main(
        ["budget", "--usage", str(files / "u.csv"), "--usage", f"otel:{files / 'o.json'}"]
        + ["--usage", f"bedrock:{files / 'b.jsonl'}", "--prices", str(files / "p.csv")]
        + ["--budgets", str(budgets), "--month", "2026-11"]
    )
    line = capsys.readouterr().out.splitlines()[1]
    assert code == 0
    assert "3.50" in line and "87.50 %" in line and line.endswith("near")


@pytest.mark.parametrize("agent", ["", "   ", None])
def test_blank_or_null_agent_is_unknown(agent):
    r = {"timestamp": "2026-11-03", "provider": "azure", "model": "m", "agent": agent}
    assert Usage.from_record(r).agent == "unknown"


def test_agent_names_are_case_sensitive_so_a_budget_must_match_exactly(files, capsys):
    # documents the current behaviour: "Triage" in the budget does not catch the "triage" agent
    code = run_budget(files, "by,name,amount,currency\nagent,Triage,1,EUR\n")
    out = capsys.readouterr().out
    assert code == 0
    assert "agent triage 1.50 EUR" in out and "agent Triage" in out
