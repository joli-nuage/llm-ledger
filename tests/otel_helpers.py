import json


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
