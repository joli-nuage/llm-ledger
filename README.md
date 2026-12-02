# LLM Ledger

**Who spent what on LLMs, per team, user, application and agent, priced with your own contracts.**

Provider invoices are per account. Your CFO wants the bill per team. LLM Ledger takes the usage records of your LLM gateways (LiteLLM, OpenTelemetry from Azure AI Gateway or API Management, Amazon Bedrock logs) and your own price book, and gives each team its share: showback or chargeback, reconciled to the cent.

```console
$ llm-ledger report --usage usage.csv --prices prices.csv --by team --month 2026-11
team     requests     input tok    output tok        cost EUR
legal           1        300000         20000            0.93
search          2        210000         14000            0.53
total                                                    1.46
```

## Why another tool?

Gateways and clouds now attribute their own traffic, and only their own. Azure AI Gateway reports tokens per user, team, app and agent for what goes through it. Amazon Bedrock Gateway (limited preview, December 2026) adds budgets per user and group for Bedrock. AgentCore estimates the cost of each agent it runs (preview, US regions). A company with LiteLLM for one team, Azure for another and Bedrock direct for a third gets three partial views, at list prices.

LLM Ledger does one thing: one ledger across all of them, at your contract prices, reconciled with the invoice, with one budget per team or agent.

- **Your prices, not list prices.** Enterprise prices are negotiated; the price book is a CSV you own, versioned by `valid_from` date.
- **Nothing silently costs zero.** A model missing from the price book is reported as unpriced, and the command exits with code 1.
- **Decimal money.** No floating point; every report states its currency, and mixed currencies are refused.
- **Input, cached input and output tokens are priced separately.**
- **No server.** Standard-library Python, CSV and JSON Lines in, a table or a CSV out.

## One ledger, several gateways

The reason this tool exists: your LLM traffic goes through more than one door. Repeat `--usage`, each source with its format, and get one report, priced at your contract, reconciled with the bill. The files are in [`examples/demo/`](examples/demo/), with made-up data and prices:

```console
$ llm-ledger report \
    --usage litellm:examples/demo/litellm-spend-logs.json \
    --usage otel:examples/demo/azure-ai-gateway-metrics.jsonl \
    --usage bedrock:examples/demo/bedrock-invocations.jsonl \
    --prices examples/demo/prices.csv --shared examples/demo/shared.csv
team      requests     input tok    output tok        cost EUR
search           3       6000000        900000           96.62
support          2       2000000        200000           28.18
risk             2       3400000        200000           10.80
legal          500      10000000       2000000            2.70
total                                                   138.30

shared costs included, split by cost: Provisioned throughput gpt-x 2026-11 100.00 EUR

$ llm-ledger reconcile ... --bill examples/demo/focus-bill.csv
month         ledger EUR        bill EUR         gap
2026-11           138.30          139.30     -0.72 %  ok
```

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
| `agent` | the AI agent that made the call (optional; `unknown` without it) |
| `provider`, `model` | as written in your price book |
| `input_tokens` | all input tokens, cached and cache-written ones included |
| `cached_input_tokens` | the part of the input read from the provider's prompt cache (optional) |
| `cache_write_input_tokens` | the part written to it (optional) |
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
- The agent is not read from LiteLLM yet: it is `unknown`.

## From OpenTelemetry: Azure AI Gateway, API Management, Langfuse

Any gateway or SDK instrumentation that follows the OpenTelemetry GenAI semantic conventions. Export the spans, or the `gen_ai.client.token.usage` metric, as OTLP JSON (the collector's file exporter works as is), then:

```
$ llm-ledger report --format otel --usage otel.jsonl --prices prices.csv --by team
```

- `provider`: `gen_ai.provider.name` (or the older `gen_ai.system`); `model`: `gen_ai.request.model`, else `gen_ai.response.model`.
- Tokens: `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`, `gen_ai.usage.cache_creation.input_tokens`. The convention says the input count SHOULD include the tokens read from and written to the cache, and the ledger reads it that way: an instrumentation that reports the provider's raw input (Anthropic's excludes the cache) is under-priced. A span whose cache counts exceed its input fails loudly.
- `team`: the `team.id`, `team` or `cost_center` attribute; `user`: `user.id` or `enduser.id`; `app`: `app`, else the resource's `service.name`; `agent`: `gen_ai.agent.name`, else `gen_ai.agent.id`. Add them in your gateway policy or as resource attributes.
- Spans: a span with the same `gen_ai.response.id` as another counts once (a gateway span and the SDK span of one call): the first one's team, user, app and agent, with the cache detail of whichever reports it, so the cost does not depend on the order of the file. Without that id, export the spans of one layer only.
- Metrics: delta points add up, dated by the start of their interval; cumulative points (the OTLP default) count once per series across the whole file, at their latest value. Export one month at a time, or use delta temporality. Metrics carry no cached tokens: all input is priced at the input rate.
- A file holds spans or metrics, not both: they describe the same calls.

## From Amazon Bedrock: model invocation logs

For the traffic that calls Bedrock without a gateway. Turn on model invocation logging, then give the ledger the records: JSON or JSON Lines, a CloudWatch Logs export (each record as a JSON string in `message`), or the gzipped S3 files.

```
$ llm-ledger report --format bedrock --usage invocations.jsonl --prices prices.csv --by team
```

- `team`, `user`, `app`, `agent`: the `requestMetadata` the caller sets (`team`, `user`, `app`, `agent`); else the IAM role and the session name of `identity.arn`, and `unknown` for the agent.
- `provider` is `bedrock`; `model` is the `modelId`. An inference profile ARN keeps its last segment (`eu.anthropic.claude-x`, or the id of an application inference profile): write that id in your price book.
- Cache reads and writes are added to the input, and priced at the cached and cache-write rates of your price book.

## Per agent

`--by agent` gives the cost of each AI agent, whichever gateway or cloud it called: the agent is read from the OpenTelemetry GenAI attributes, the Bedrock request metadata or the native `agent` field.

```
$ llm-ledger report --usage otel:agents.jsonl --usage bedrock:invocations.jsonl --prices prices.csv --by agent
```

## Budgets across every gateway

Each gateway can cap its own traffic. A team that uses two of them has two half-budgets and no total. Give the ledger one budget per team, user, app or agent:

```
by,name,amount,currency
team,search,100,EUR
team,support,25,EUR
agent,triage,300,EUR
```

```console
$ llm-ledger budget \
    --usage litellm:examples/demo/litellm-spend-logs.json \
    --usage otel:examples/demo/azure-ai-gateway-metrics.jsonl \
    --usage bedrock:examples/demo/bedrock-invocations.jsonl \
    --prices examples/demo/prices.csv --shared examples/demo/shared.csv \
    --budgets examples/demo/budgets.csv --month 2026-11
group    by             spent EUR      budget EUR        used
search   team               96.62          100.00     96.62 %  near
support  team               28.18           25.00    112.72 %  OVER
risk     team               10.80           30.00     36.00 %  ok

no budget: team legal 2.70 EUR
shared costs included, split by cost: Provisioned throughput gpt-x
```

- `near` from 80 % of the budget; `OVER` beyond it, and the command exits with 1: run it in CI or a nightly job to alert.
- Spending is rounded to the cent before the check. Only the dimensions named in the file are checked.
- Spending without a budget is listed, never hidden, and a budget with no spending that month is flagged (a misspelt name). Unpriced records also exit with 1: the spending would be understated.
- Shared costs (`--shared`) are split before the check, as in the report.

## Reconcile with the bill

The metric that matters: does the ledger match what you pay? Export the provider bill in FOCUS (Azure Cost Management, AWS Data Exports and Google Cloud billing all can), then:

```
$ llm-ledger reconcile --usage usage.csv --prices prices.csv --bill focus.csv --service openai --month 2026-11
month         ledger EUR        bill EUR         gap
2026-11          2024.00         2054.80     -1.50 %  ok
```

- `--service` keeps the bill lines whose `ServiceName` contains it; taxes, credits and adjustments (`ChargeCategory`) are left out.
- `--cost-column EffectiveCost` compares with amortized commitments instead of `BilledCost`.
- Beyond `--tolerance` (2 % by default) the command exits with 1: the price book is wrong, or some traffic bypasses the gateway.

## Hand it to finance: FOCUS

`report --focus allocation.csv` writes one row per month, team (or user, or app), provider and model, in FOCUS columns (`ChargePeriodStart`, `BilledCost` and `EffectiveCost`, `BillingCurrency`, `ConsumedQuantity` in tokens, input and output together, `Tags`), plus `x_AllocationKey`, `x_AllocationValue` and `x_Requests`. Finance loads it next to the rest of the cloud bill.

## Shared costs

Provisioned throughput, reserved capacity or a platform's fixed fee are on the bill but on no request. Put them in a file, and the report splits each one between the teams (or users, or apps) in proportion to their cost that month, on one provider if the line names it:

```
month,label,amount,currency,provider
2026-11,PTU gpt-x,4000,EUR,azure
```

```
$ llm-ledger report --usage usage.csv --prices prices.csv --by team --shared shared.csv
```

The shares are rounded to the cent and add up to the amount. They are added to each team's cost, to `--csv`, and to `--focus` as rows with their provider and their label (`SkuId`, `x_SharedCost`). Give the same file to `reconcile --shared`: the bill carries these costs too.

## Price book

| field | meaning |
|---|---|
| `provider`, `model` | matched against usage records |
| `input_per_mtok`, `output_per_mtok` | price per million tokens |
| `cached_input_per_mtok` | optional; defaults to the input price |
| `cache_write_per_mtok` | optional, for providers that bill cache writes above the input price; defaults to the input price |
| `currency` | one currency per report |
| `valid_from` | the date this price applies from |

The files in `examples/` use made-up prices: replace them with your contract's.

## Roadmap

See [docs/roadmap.md](docs/roadmap.md) and [docs/spec.md](docs/spec.md).

## License

Apache-2.0
