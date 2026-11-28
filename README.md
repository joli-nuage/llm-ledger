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

Observability tools already trace every call. LLM Ledger does one thing: the financial decision.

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

- Adapters for gateway exports (LiteLLM, Azure API Management, Amazon Bedrock invocation logs).
- Allocation of shared costs such as provisioned throughput.
- Reconciliation against provider invoices.

See [docs/spec.md](docs/spec.md).

## License

Apache-2.0
