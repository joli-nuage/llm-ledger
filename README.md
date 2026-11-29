# LLM Ledger

**Who spent what on LLMs, per team, user and application, priced with your own contracts.**

Provider invoices are per account. Your CFO wants the bill per team. LLM Ledger takes the usage records of your LLM gateway and your own price book, and gives each team its share: showback or chargeback, reconciled to the cent.

```console
$ llm-ledger report --usage usage.csv --prices prices.csv --by team --month 2026-11
team     requests     input tok    output tok        cost EUR
legal           1        300000         20000            0.93
search          2        210000         14000            0.53
total                                                    1.46
```

## Why another tool?

Gateways and clouds already attribute their own traffic. LLM Ledger does one thing: one ledger across all of them, at your contract prices, reconciled with the invoice.

- **Your prices, not list prices.** Enterprise prices are negotiated; the price book is a CSV you own, versioned by `valid_from` date.
- **Nothing silently costs zero.** A model missing from the price book is reported as unpriced, and the command exits with code 1.
- **Decimal money.** No floating point; every report states its currency, and mixed currencies are refused.
- **Input, cached input and output tokens are priced separately.**
- **No server.** Standard-library Python, CSV and JSON Lines in, a table or a CSV out.

## Install

```console
pip install git+https://github.com/joli-nuage/llm-ledger
```

## Usage records

One line per request, CSV or JSON Lines:

| field | meaning |
|---|---|
| `timestamp` | ISO 8601 |
| `user`, `team`, `app` | who and what to charge |
| `provider`, `model` | as written in your price book |
| `input_tokens` | all input tokens, cached ones included |
| `cached_input_tokens` | the cached part of the input (optional) |
| `output_tokens` | output tokens |

## From your gateway: LiteLLM

Export the per-request LiteLLM spend logs (`/spend/logs/v2`, `/spend/logs?summarize=false`, or the `LiteLLM_SpendLogs` table as JSON Lines), then:

```
$ llm-ledger report --format litellm --usage spend_logs.json --prices prices.csv --by team
```

- `team`: the key's team alias, else its team id, else `unassigned`.
- `app`: the first request tag, else `unknown`. Tag your requests to get a per-application view.
- `provider` and `model`: `custom_llm_provider`, else the prefix of `model` (`azure/gpt-x` gives `azure` and `gpt-x`).
- Responses served from LiteLLM's own cache (`cache_hit`) cost nothing at the provider: they are skipped.
- Provider-side cached input tokens are not read yet: they count as 0.
- Daily summaries (the default of `/spend/logs`) carry no per-request tokens and are rejected.
- LiteLLM's own `spend` is ignored: every record is priced with your price book.

## Price book

| field | meaning |
|---|---|
| `provider`, `model` | matched against usage records |
| `input_per_mtok`, `output_per_mtok` | price per million tokens |
| `cached_input_per_mtok` | optional; defaults to the input price |
| `currency` | one currency per report |
| `valid_from` | the date this price applies from |

The files in `examples/` use made-up prices: replace them with your contract's.

## Roadmap

LiteLLM is done. Next: OpenTelemetry GenAI input (Azure AI Gateway, API Management, Langfuse), Amazon Bedrock, reconciliation against the provider bill, FOCUS output. See [docs/roadmap.md](docs/roadmap.md) and [docs/spec.md](docs/spec.md).

## License

Apache-2.0
