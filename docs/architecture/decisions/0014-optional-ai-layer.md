# ADR-0014: Optional, evidence-grounded AI layer

- **Status:** Accepted — approved by the owner on 2026-12-11; implemented in Milestone 8
- **Date:** 2026-12-11

## Context

The plan allows AI to explain evidence but never to invent symbols, dependencies, test results or
metrics. The product must remain useful with no key configured, and private code must not be sent
to a provider without explicit configuration and disclosure. Prompt 8 asks for a
provider-independent contract, timeouts, limited retries, token and cost safeguards, logging that
doesn't leak source, citations to indexed locations, and validation of unsupported claims.

## Options considered

1. **Provider interface with Anthropic Claude as the first real provider** (chosen), plus disabled
   and mock providers.
2. **Other hosted providers first:** equally possible behind the same interface.
3. **Local models (for example through Ollama):** no data egress; lower quality and heavier
   operations. A good later provider for privacy-sensitive deployments.
4. **No AI:** the deterministic documentation already meets the MVP; AI is an optional layer.

## Decision

**Contract.** `ExplanationProvider.explain(task, evidence_pack) -> GroundedAnswer`.
`DisabledProvider` is the default and explains why AI is unavailable. `MockProvider` returns
deterministic answers for tests and demos. `AnthropicProvider` uses the official `anthropic`
Python SDK.

**Evidence and citations.** An evidence pack holds only indexed facts with IDs (for example
`sym:<id>`, `file:<id>#L10-24`, `edge:<id>`) and bounded code excerpts. The model must return
structured output: a list of claims, each with the evidence IDs it relies on, plus stated
limitations. The server rejects or flags claims whose IDs are missing or not in the pack, stores
the rest separately from deterministic facts, and labels them as AI-generated everywhere.
Anthropic's built-in citations feature can't be combined with structured outputs, which is one more
reason to use our own evidence IDs.

**Execution.** AI requests run as `ai_explain` jobs in the worker, never inside HTTP requests. The
model gets no tools and its output is never executed. Repository text inside the evidence is
treated as data; instructions in it carry no authority.

**Model.** Default `claude-opus-5-5` (Anthropic's current default recommendation), configurable per
deployment; cheaper models are the owner's call after a cost review in Milestone 8.

**Safeguards.** Input size checked with the token-counting endpoint before sending; explicit output
cap; per-workspace monthly token budget; request timeout well below the SDK's 10-minute default;
the SDK's built-in retries (2 by default) and no extra retry loop; answers cached per workspace,
snapshot, subject, prompt version and model; refusals (`stop_reason == "refusal"`) handled as a
distinct outcome.

**Privacy.** Enabling AI requires a workspace owner to accept a disclosure naming the provider and
what is sent; obvious secrets (keys, tokens, private-key blocks) are redacted from excerpts; usage
is recorded as token counts and status only; prompts and responses are not logged. The provider's
data-retention terms are checked and linked in the disclosure in Milestone 8.

## Consequences

- All MVP journeys work and are tested with AI disabled (PRD AC-15).
- Citations make claims checkable, but a model can still cite real evidence and misread it; the UI
  separates facts from explanations to keep this visible.
- AI answers arrive asynchronously (job plus polling), which fits long-running model calls.

## Verification

- Anthropic API guidance as of November 2026 (model table, structured outputs, citations
  compatibility, refusal stop reason, SDK timeout and retry defaults), from Anthropic's Claude API
  skill reference; **re-verified against live documentation in Milestone 8 before any code is
  written.**
- PyPI, 2026-12-10: `anthropic` 2.20.0 (Python SDK).
- Pricing listed for `claude-opus-5-5` at the time of writing: $4 per million input tokens and $20
  per million output tokens; re-checked in Milestone 8.
