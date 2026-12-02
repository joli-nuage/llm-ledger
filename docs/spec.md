# LLM Ledger: spec

- **The problem**: once a company opens LLMs to its teams, nobody can say who spent what, on which model, for which application. Provider invoices are per account, not per team.
- **The user**: the platform or FinOps owner of an enterprise GenAI platform (an LLM gateway in front of Azure OpenAI, Bedrock, Vertex AI, OpenAI or Anthropic) who has to answer the CFO and recharge costs to teams.
- **The core loop**: every month, feed the gateway's usage records and the company's own price book, get the cost per team, user and application, and send each team its share (showback or chargeback).
- **The MVP metric**: a monthly report that reconciles with the provider invoices within 2 %, produced in one command.
- **The stop criterion**: if three platform owners say one gateway already carries all their LLM traffic and gives them this per team, we stop. (Revised on 2026-12-02: Azure AI Gateway and Amazon Bedrock Gateway now attribute and budget their own traffic; the gap left is the company with several of them.)

## Acceptance criteria
1. Given usage records and a price book, when I run `llm-ledger report --by team`, then I get the cost of each team, with input, output and cached tokens priced separately.
2. Given a model that is missing from the price book, when I run the report, then its records are listed as unpriced, never counted as zero.
3. Given two prices for the same model with different `valid_from` dates, when records span both dates, then each record is priced with the price in force on its own date.
4. Money is computed in decimal, never in floating point, and every report states its currency.
5. Given a LiteLLM spend logs export, when I run the report with `--format litellm`, then I get the same report as from the equivalent native records, cache hits excluded.
6. Given an OpenTelemetry export (GenAI spans or token usage metrics) or Bedrock model invocation logs, when I run the report with `--format otel` or `--format bedrock`, then every model call is priced once, with its team, user and app.
7. Given the ledger and the provider bill as a FOCUS export, when I run `llm-ledger reconcile`, then I get the gap per month in percent, and exit code 1 beyond the tolerance.
8. Given `report --focus`, then finance gets one allocation row per month, team, provider and model, in FOCUS columns.
9. Given shared costs for a month (provisioned throughput, fixed fees), when I run `report --shared`, then each is split between the groups in proportion to their cost that month, on its provider if named, rounded to the cent and adding up to the amount, and a cost no usage can carry is refused; `reconcile --shared` adds them to the ledger.
10. Given a price for cache writes, cache-written input tokens (native records, Bedrock logs and OpenTelemetry spans) are priced at it; without it, at the input price.
11. Given several sources (`--usage litellm:a.json --usage otel:b.jsonl --usage bedrock:c.jsonl`), when I run the report or the reconciliation, then they make one ledger.
12. Given records that name their agent (native `agent`, OpenTelemetry `gen_ai.agent.name` or `gen_ai.agent.id`, Bedrock `requestMetadata.agent`), when I run `report --by agent`, then I get the cost of each agent across all sources; a record without an agent counts as `unknown`.
13. Given a budget file (`by,name,amount,currency`) and a month, when I run `llm-ledger budget`, then each budget shows its spending, shared costs included and rounded to the cent, in percent and as `ok`, `near` (80 % or more) or `OVER` (beyond the budget); the command exits with 1 if a budget is over or a record is unpriced, and lists the spending that has no budget; a budget in another currency is refused.

## Not now
- No dashboard, no database, no SaaS: a CLI and files (CSV, JSON Lines).
- No bundled vendor prices: prices are contractual; the price book is yours.

## Open questions
- Provider-side cache reads and writes from LiteLLM: not read yet. Exports carry them in `metadata.usage_object`, but whether `prompt_tokens` includes them depends on the provider shape; settle it on real anonymized logs.
- Allocation of shared costs (provisioned throughput, reserved capacity) between teams.
