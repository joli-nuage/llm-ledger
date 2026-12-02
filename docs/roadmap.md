# Roadmap

Reviewed on 2026-11-29 against what already exists; updated on 2026-12-02 after AWS re:Invent.

## What already exists, and the gap
- **Gateways attribute their own traffic.** LiteLLM tracks spend by key, user, team and tag. Langfuse, Bifrost, Portkey and Kong do the same for the traffic they proxy. Azure AI Gateway (GA, November 2026) emits OpenTelemetry token metrics, and API Management has `llm-emit-token-metric`.
- **Clouds attribute their own bill.** Amazon Bedrock attributes cost through application inference profiles, projects and, since April 2026, IAM principals in CUR 2.0. Azure Cost Management and FOCUS exports carry tokens as consumed quantities.
- **December 2026, re:Invent.** Amazon Bedrock Gateway (limited preview) gives model access by identity (IAM, Okta, Entra ID) with budgets per user and group, and costs by model, provider, token type and identity, for Bedrock. AgentCore estimates costs per agent and session (preview, US regions). Each cloud now budgets its own door.
- **Small CLIs price logs at list prices.** tokencost and llm-usage-report are examples, and they mostly target one provider's response logs.

The gap LLM Ledger fills: a company with **several gateways and clouds** (LiteLLM for one team, Azure AI Gateway for another, Bedrock direct for a third) gets **one ledger**, priced at **its contract rates**, and **reconciled with the invoice**. It is not a gateway, a proxy, a tracer or a dashboard.

## Done
- 0.1: the native format and the price book; LiteLLM spend logs.
- 0.2: OpenTelemetry GenAI input (spans and token usage metrics, OTLP JSON): Azure AI Gateway, API Management, Langfuse and the SDK instrumentations.
- 0.3: Amazon Bedrock model invocation logs.
- 0.4: `llm-ledger reconcile`: the ledger against the provider bill (a FOCUS export), month by month, with the gap in percent.
- 0.5: FOCUS output (`report --focus`).
- 0.6: a cache-write price in the price book; shared costs (provisioned throughput, fixed fees) split by cost (`report --shared`).
- 0.7: several sources in one ledger (`--usage FORMAT:PATH`, repeated), and a demo from three gateways to the bill (`examples/demo/`).
- 0.8: the agent as a dimension (`--by agent`, from OpenTelemetry GenAI, Bedrock request metadata and native records); budgets across every gateway (`llm-ledger budget`); cache writes from OpenTelemetry spans.

## Next
| What | Why |
|---|---|
| Tested against real, anonymized exports of each source | the formats above follow the documentation; a field renamed upstream must fail loudly, not cost zero; and an instrumentation that leaves the cache out of `gen_ai.usage.input_tokens` is under-priced without an error |
| Native bill formats beside FOCUS: AWS CUR 2.0 (IAM principals, inference profiles) and the Azure cost export | for the companies that do not export FOCUS yet; FOCUS first, because the three clouds export it |
| Cache reads and writes from LiteLLM spend logs | LiteLLM logs them in `metadata.usage_object`, but whether `prompt_tokens` includes them depends on the provider (OpenAI-style or Anthropic-style); reading them wrong would count tokens twice, so this waits for real anonymized logs of both shapes |
| Bedrock Gateway and AgentCore cost exports | when their formats leave preview and are documented |
| The agent from LiteLLM spend logs | once a stable field carries it |
| Vertex AI request logs; Kong and Portkey exports | when someone asks |
| A PyPI release | `pip install llm-ledger` |

## Not now
A hosted version, a database, a dashboard, a proxy, bundled list prices.
