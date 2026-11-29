import json
from decimal import Decimal

import pytest

from llm_ledger.bedrock import from_bedrock, load_bedrock
from llm_ledger.ledger import Price, aggregate
from llm_ledger.otel import load_otel


def attrs(**kw):
    out = []
    for k, v in kw.items():
        key = k.replace("__", ".")
        if isinstance(v, int):
            out.append({"key": key, "value": {"intValue": str(v)}})
        else:
            out.append({"key": key, "value": {"stringValue": v}})
    return out


def span(**kw):
    base = {
        "gen_ai__provider__name": "azure.ai.openai",
        "gen_ai__request__model": "gpt-x",
        "gen_ai__usage__input_tokens": 1000,
        "gen_ai__usage__output_tokens": 200,
        "team__id": "search",
        "user__id": "alice",
    }
    base.update(kw)
    return {
        "name": "chat gpt-x",
        "startTimeUnixNano": "1793696400000000000",  # 2026-11-03T09:00:00Z
        "attributes": attrs(**{k: v for k, v in base.items() if v is not None}),
    }


def traces(*spans, service="assistant"):
    return {"resourceSpans": [{"resource": {"attributes": attrs(service__name=service)}, "scopeSpans": [{"spans": list(spans)}]}]}


def write(tmp_path, data, name="otel.json"):
    p = tmp_path / name
    p.write_text(data if isinstance(data, str) else json.dumps(data))
    return p


def test_otel_spans_become_usage_records(tmp_path):
    [u] = load_otel(write(tmp_path, traces(span(gen_ai__usage__cache_read__input_tokens=400))))
    assert (u.timestamp, u.team, u.user, u.app, u.provider, u.model) == (
        "2026-11-03T09:00:00Z",
        "search",
        "alice",
        "assistant",
        "azure.ai.openai",
        "gpt-x",
    )
    assert (u.input_tokens, u.output_tokens, u.cached_input_tokens, u.requests) == (1000, 200, 400, 1)


def test_otel_falls_back_to_the_deprecated_names_and_the_response_model(tmp_path):
    s = span(
        gen_ai__provider__name=None,
        gen_ai__system="openai",
        gen_ai__request__model=None,
        gen_ai__response__model="gpt-y",
        gen_ai__usage__input_tokens=None,
        gen_ai__usage__prompt_tokens=10,
        gen_ai__usage__output_tokens=None,
        gen_ai__usage__completion_tokens=5,
        team__id=None,
        user__id=None,
    )
    [u] = load_otel(write(tmp_path, traces(s)))
    assert (u.provider, u.model, u.input_tokens, u.output_tokens, u.team, u.user) == (
        "openai",
        "gpt-y",
        10,
        5,
        "unassigned",
        "unknown",
    )


def test_otel_skips_spans_without_token_usage(tmp_path):
    other = {"name": "http", "startTimeUnixNano": "1793696400000000000", "attributes": attrs(http__method="GET")}
    assert len(load_otel(write(tmp_path, traces(span(), other)))) == 1


def test_otel_token_usage_metrics_count_requests_once(tmp_path):
    def point(token_type, total, count):
        return {
            "attributes": attrs(
                gen_ai__token__type=token_type,
                gen_ai__provider__name="openai",
                gen_ai__request__model="gpt-x",
                team__id="legal",
            ),
            "timeUnixNano": "1793696400000000000",
            "count": str(count),
            "sum": total,
        }

    metrics = {
        "resourceMetrics": [
            {
                "resource": {"attributes": attrs(service__name="contracts")},
                "scopeMetrics": [
                    {
                        "metrics": [
                            {
                                "name": "gen_ai.client.token.usage",
                                "histogram": {"dataPoints": [point("input", 3000, 3), point("output", 600, 3)]},
                            }
                        ]
                    }
                ],
            }
        ]
    }
    records = load_otel(write(tmp_path, metrics))
    prices = [Price("openai", "gpt-x", Decimal(2), Decimal(8), None, "EUR", "2026-01-01")]
    r = aggregate(records, prices, by="team")
    assert r.rows["legal"].requests == 3
    assert (r.rows["legal"].input_tokens, r.rows["legal"].output_tokens) == (3000, 600)
    assert r.total == Decimal("0.0108")  # 3000 x 2 + 600 x 8, per million


def test_otel_reads_a_collector_file_export_one_request_per_line(tmp_path):
    text = json.dumps(traces(span())) + "\n" + json.dumps(traces(span(), span())) + "\n"
    assert len(load_otel(write(tmp_path, text, "otel.jsonl"))) == 3


@pytest.mark.parametrize("content", ["", "[1, 2]", '{"resourceSpans": "x"}', "not json"])
def test_otel_malformed_exports_give_a_clear_error(tmp_path, content):
    with pytest.raises(ValueError):
        load_otel(write(tmp_path, content))


def bedrock(**kw):
    base = {
        "schemaType": "ModelInvocationLog",
        "timestamp": "2026-11-03T12:00:00Z",
        "requestId": "r1",
        "operation": "Converse",
        "modelId": "anthropic.claude-x-v1:0",
        "identity": {"arn": "arn:aws:sts::123456789012:assumed-role/SearchTeam/alice"},
        "requestMetadata": {"team": "search", "app": "assistant"},
        "input": {"inputTokenCount": 1000, "cacheReadInputTokenCount": 500},
        "output": {"outputTokenCount": 100},
    }
    base.update(kw)
    return base


def test_bedrock_invocation_logs_become_usage_records():
    u = from_bedrock(bedrock())
    assert (u.timestamp, u.team, u.user, u.app, u.provider, u.model) == (
        "2026-11-03T12:00:00Z",
        "search",
        "alice",
        "assistant",
        "bedrock",
        "anthropic.claude-x-v1:0",
    )
    # Bedrock counts cache reads apart from inputTokenCount: the ledger counts them inside the input
    assert (u.input_tokens, u.cached_input_tokens, u.output_tokens) == (1500, 500, 100)


def test_bedrock_falls_back_to_the_iam_role_for_the_team():
    u = from_bedrock(bedrock(requestMetadata=None, input={"inputTokenCount": 10}))
    assert (u.team, u.user, u.app) == ("SearchTeam", "alice", "unknown")


def test_bedrock_reads_json_lines_and_skips_other_schema_types(tmp_path):
    p = tmp_path / "bedrock.jsonl"
    p.write_text(json.dumps(bedrock()) + "\n" + json.dumps({"schemaType": "Other"}) + "\n")
    assert len(load_bedrock(p)) == 1


@pytest.mark.parametrize("bad", [{"timestamp": None}, {"input": {"inputTokenCount": -1}}, {"output": {"outputTokenCount": "x"}}])
def test_bedrock_rejects_invalid_records(bad):
    with pytest.raises(ValueError):
        from_bedrock(bedrock(**bad))


def test_otel_cumulative_metrics_keep_the_latest_point_of_each_series(tmp_path):
    def point(total, count, at):
        return {
            "attributes": attrs(gen_ai__token__type="input", gen_ai__provider__name="openai", gen_ai__request__model="m"),
            "startTimeUnixNano": "1793696400000000000",
            "timeUnixNano": at,
            "count": str(count),
            "sum": total,
        }

    def export(temporality):
        return {
            "resourceMetrics": [
                {
                    "scopeMetrics": [
                        {
                            "metrics": [
                                {
                                    "name": "gen_ai.client.token.usage",
                                    "histogram": {
                                        "aggregationTemporality": temporality,
                                        "dataPoints": [
                                            point(100, 1, "1793696460000000000"),
                                            point(300, 3, "1793696520000000000"),
                                        ],
                                    },
                                }
                            ]
                        }
                    ]
                }
            ]
        }

    [cumulative] = load_otel(write(tmp_path, export(2)))
    assert (cumulative.input_tokens, cumulative.requests) == (300, 3)
    delta = load_otel(write(tmp_path, export(1), "delta.json"))
    assert sum(u.input_tokens for u in delta) == 400


def cumulative_export(total, count, at, start="1793696400000000000"):
    return {
        "resourceMetrics": [
            {
                "resource": {"attributes": attrs(service__name="contracts")},
                "scopeMetrics": [
                    {
                        "metrics": [
                            {
                                "name": "gen_ai.client.token.usage",
                                "histogram": {
                                    "aggregationTemporality": 2,
                                    "dataPoints": [
                                        {
                                            "attributes": attrs(
                                                gen_ai__token__type="input",
                                                gen_ai__provider__name="openai",
                                                gen_ai__request__model="m",
                                            ),
                                            "startTimeUnixNano": start,
                                            "timeUnixNano": at,
                                            "count": str(count),
                                            "sum": total,
                                        }
                                    ],
                                },
                            }
                        ]
                    }
                ],
            }
        ]
    }


def test_otel_cumulative_series_count_once_across_the_lines_of_a_file_export(tmp_path):
    text = (
        json.dumps(cumulative_export(100, 1, "1793696460000000000"))
        + "\n"
        + json.dumps(cumulative_export(300, 3, "1793696520000000000"))
        + "\n"
    )
    [u] = load_otel(write(tmp_path, text, "metrics.jsonl"))
    assert (u.input_tokens, u.requests) == (300, 3)


def test_otel_refuses_spans_and_metrics_in_the_same_file(tmp_path):
    doc = {**traces(span()), **cumulative_export(100, 1, "1793696460000000000")}
    with pytest.raises(ValueError, match="one or the other"):
        load_otel(write(tmp_path, doc))


def test_otel_spans_with_the_same_response_id_count_once(tmp_path):
    a = span(gen_ai__response__id="resp-1")
    b = span(gen_ai__response__id="resp-1")
    c = span(gen_ai__response__id="resp-2")
    assert len(load_otel(write(tmp_path, traces(a, b, c)))) == 2


def test_otel_delta_points_are_dated_by_the_start_of_their_interval(tmp_path):
    doc = cumulative_export(100, 1, "1796083200000000000", start="1796079600000000000")  # 2026-11-30 23:00 to 12-01 00:00
    doc["resourceMetrics"][0]["scopeMetrics"][0]["metrics"][0]["histogram"]["aggregationTemporality"] = 1
    [u] = load_otel(write(tmp_path, doc))
    assert u.day == "2026-11-30"


def test_bedrock_inference_profile_arns_keep_their_id():
    u = from_bedrock(bedrock(modelId="arn:aws:bedrock:eu-west-3:123456789012:inference-profile/eu.anthropic.claude-x"))
    assert u.model == "eu.anthropic.claude-x"


def test_bedrock_reads_cloudwatch_events_and_gzipped_s3_files(tmp_path):
    import gzip

    events = tmp_path / "cw.json"
    events.write_text(json.dumps({"events": [{"timestamp": 1, "message": json.dumps(bedrock())}]}))
    assert len(load_bedrock(events)) == 1
    gz = tmp_path / "s3.json.gz"
    gz.write_bytes(gzip.compress((json.dumps(bedrock()) + "\n").encode()))
    assert len(load_bedrock(gz)) == 1
