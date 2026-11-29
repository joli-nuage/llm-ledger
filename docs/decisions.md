# Decisions

| Date | Choice | Why | Set aside |
|---|---|---|---|
| 2026-11-28 | Python 3.12, standard library only, a CLI reading CSV and JSON Lines | runs anywhere a platform team runs scripts; nothing to host | FastAPI and a database: later, if a hosted version is ever needed |
| 2026-11-28 | `decimal.Decimal` for money | invoices must reconcile to the cent | floats |
| 2026-11-28 | Apache-2.0 | friendly to enterprise legal teams, with a patent grant | MIT |
| 2026-11-29 | LiteLLM first, from its spend logs | the most common open source gateway; its export already carries team, user and tags | Azure API Management and Bedrock logs (next); LiteLLM's own `spend` (contract prices differ from list prices) |
