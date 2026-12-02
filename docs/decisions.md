# Decisions

| Date | Choice | Why | Set aside |
|---|---|---|---|
| 2026-11-28 | Python 3.12, standard library only, a CLI reading CSV and JSON Lines | runs anywhere a platform team runs scripts; nothing to host | FastAPI and a database: later, if a hosted version is ever needed |
| 2026-11-28 | `decimal.Decimal` for money | invoices must reconcile to the cent | floats |
| 2026-11-28 | Apache-2.0 | friendly to enterprise legal teams, with a patent grant | MIT |
| 2026-11-29 | LiteLLM first, from its spend logs | the most common open source gateway; its export already carries team, user and tags | Azure API Management and Bedrock logs (next); LiteLLM's own `spend` (contract prices differ from list prices) |
| 2026-11-29 | Roadmap: OpenTelemetry GenAI input, Bedrock, reconcile, FOCUS output (docs/roadmap.md) | gateways and clouds already attribute their own traffic; the gap is one ledger across them, at contract prices, reconciled with the invoice | a gateway, a proxy, a dashboard |
| 2026-11-29 | OpenTelemetry GenAI as the second input, before a native Azure format | one adapter covers Azure AI Gateway, API Management, Langfuse and the SDK instrumentations; it follows a standard | one adapter per Azure export |
| 2026-11-29 | Reconcile against FOCUS exports | the three clouds export their bills in FOCUS | one parser per cloud bill format |
| 2026-11-29 | Shared costs split in proportion to each group's cost | the simplest rule finance accepts, and the one the bill already reflects | per token (models differ in price), equal shares |
| 2026-11-30 | `--usage FORMAT:PATH`, repeated, for several sources | one ledger across gateways and clouds is the reason the tool exists; one flag keeps the command readable | one command per source, merged afterwards |
| 2026-12-02 | The agent as a sixth dimension, and budgets in the ledger (`llm-ledger budget`) | re:Invent and Ignite moved cost and budgets to the agent and the identity, but each cloud inside its own walls; a cross-gateway budget is what none of them gives | budget enforcement in the request path (that is the gateway's job), Bedrock Gateway and AgentCore exports before their formats are documented |
| 2026-12-02 | Budgets are checked on spending rounded to the cent | what finance reads on the bill; a tenth of a cent must not flip a team to OVER | the exact decimal, which can show 1.00 of 1.00 as OVER |
| 2026-12-02 | Cache writes from OpenTelemetry spans (`gen_ai.usage.cache_creation.input_tokens`), not yet from LiteLLM | the OpenTelemetry convention says the input count SHOULD include cache reads and writes, one rule for every instrumentation that follows it; LiteLLM's `prompt_tokens` includes them or not depending on the provider | guessing the provider shape from the model name |
| 2026-12-02 | Two spans of one call (same `gen_ai.response.id`): the first one's attribution, the larger cache counts of the two | a gateway span often carries the team and the SDK span the cache detail; keeping only the first made the cost depend on the order of the file | keeping the span with more detail whole (it can lose the team) |
