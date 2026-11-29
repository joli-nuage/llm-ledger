# Roadmap

Reviewed on 2026-11-29 against what already exists.

## What already exists, and the gap
- **Gateways attribute their own traffic.** LiteLLM tracks spend by key, user, team and tag. Langfuse, Bifrost, Portkey and Kong do the same for the traffic they proxy. Azure AI Gateway (GA, November 2026) emits OpenTelemetry token metrics, and API Management has `llm-emit-token-metric`.
- **Clouds attribute their own bill.** Amazon Bedrock attributes cost through application inference profiles, projects and, since April 2026, IAM principals in CUR 2.0. Azure Cost Management and FOCUS exports carry tokens as consumed quantities.
- **Small CLIs price logs at list prices.** tokencost and llm-usage-report are examples, and they mostly target one provider's response logs.

The gap LLM Ledger fills: a company with **several gateways and clouds** (LiteLLM for one team, Azure AI Gateway for another, Bedrock direct for a third) gets **one ledger**, priced at **its contract rates**, and **reconciled with the invoice**. It is not a gateway, a proxy, a tracer or a dashboard.

## Next
| Version | What | Why |
|---|---|---|
| 0.2 | OpenTelemetry GenAI input (`--format otel`): token metrics or spans with `gen_ai.*` attributes, exported as JSON | one adapter for Azure AI Gateway, API Management, Langfuse and any gateway that follows the GenAI semantic conventions |
| 0.3 | Amazon Bedrock: model invocation logs, plus the CUR 2.0 line items for IAM principals and inference profiles | the Bedrock-direct traffic that no gateway sees |
| 0.4 | `llm-ledger reconcile`: the ledger against the provider bill (a FOCUS export, CUR 2.0, the Azure cost export), per provider and month, with the gap in percent | the spec metric: reconcile to within 2 % |
| 0.5 | FOCUS output: one allocation row per team and month, in FOCUS columns | finance loads it next to the rest of the cloud bill |
| later | shared and provisioned costs (PTU, provisioned throughput) split between teams; Vertex AI; Kong and Portkey exports, when someone asks | |

## Not now
A hosted version, a database, a dashboard, a proxy, bundled list prices.
