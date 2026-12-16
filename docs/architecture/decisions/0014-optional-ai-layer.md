# ADR-0014: Optional, evidence-grounded AI layer

- **Status:** Accepted — approved by the owner on 2026-12-11; implemented in Milestone 8 (see
  Implementation below)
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

## Implementation (Milestone 8)

As decided above, with these details (code: `apps/backend/src/codeatlas/ai`; privacy notes:
[docs/privacy/AI.md](../../privacy/AI.md)):

- **Contract.** `ExplanationProvider` has `count_tokens(request)` and `explain(request, pack) ->
  ProviderResult` (answered, refused or truncated, with usage and the model that answered);
  `validation.validate` turns the answer into a `GroundedAnswer`. Providers: disabled (default),
  mock (development only; production refuses it) and Anthropic.
- **Evidence IDs.** The model sees short local IDs (`M1`, `S3`, `I2`, `R1`, `D1`, `C1`); each
  maps to a stable reference (`sym:<uuid>`, `code:<file uuid>#L3-9`) that is stored with the
  answer. Short IDs are easier for the model to copy exactly.
- **Validation.** A claim is kept only if it cites at least one ID, every ID is in the pack, and
  every name it puts in backticks appears in the evidence it cites. Removed claims are counted,
  never shown. An answer with no supported claim is stored as nothing.
- **Request.** `client.beta.messages.create` with `output_config.format` (JSON schema from
  `ModelAnswer`) and `effort` (`medium`, set explicitly), no tools, `max_tokens` 16,000 (thinking
  included), a 120-second timeout and the SDK's 2 retries; the input is counted first with the
  free `count_tokens` endpoint against a 30,000-token cap. `thinking` is left out: Claude Opus 5.5
  thinks adaptively and rejects turning it off.
- **Refusals.** `stop_reason == "refusal"` is checked before the content is read. The server-side
  refusal fallback (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`) is on by
  default and can be turned off (`CODEATLAS_AI_REFUSAL_FALLBACK=false`); the model that answered is
  recorded and shown. This is new since this ADR was accepted; the owner approved it on
  2026-12-13.
- **Budget.** The worker reserves input plus the output cap under a per-workspace advisory lock
  before sending, then records actual usage; the API refuses requests when the reservation can't
  fit. Owners can lower their workspace's budget below the deployment's.
- **Leases.** The provider call runs in a thread while the job keeps renewing its lease, so a slow
  call is never picked up and sent a second time by another worker.
- **Caching.** An explanation is stored once per snapshot, module, prompt version and requested
  model; asking again returns it.
- **The SDK is imported only when the Anthropic provider is used**, so workers and APIs without AI
  don't pay its start-up cost.

## Consequences

- All MVP journeys work and are tested with AI disabled (PRD AC-15).
- Citations make claims checkable, but a model can still cite real evidence and misread it; the UI
  separates facts from explanations to keep this visible.
- AI answers arrive asynchronously (job plus polling), which fits long-running model calls.

## Verification

- Anthropic API guidance as of November 2026 (model table, structured outputs, citations
  compatibility, refusal stop reason, SDK timeout and retry defaults), from Anthropic's Claude API
  skill reference.
- **Re-verified on 2026-12-12, before the code was written,** against live documentation:
  structured outputs (`output_config.format`, schema limits, refusals and `max_tokens` can break the
  schema, only the schema is cached for 24 hours, a field asking for reasoning can be refused as
  `reasoning_extraction`); token counting (free, an estimate, accepts `output_config`); API and
  data retention (commercial policy deletes API inputs and outputs within 30 days; flagged content
  up to 2 years; Opus 5.5 isn't a 30-day "Covered Model"); pricing (Opus 5.5 $4 / $20, Sonnet 5.5
  $2 / $10, Haiku 5.5 $0.10 / $0.50 per million tokens).
- PyPI: `anthropic` 2.20.0, uploaded 2026-12-10, requires Python 3.10+ and `httpx2`. Its types
  confirm `fallbacks: Iterable[...] | Literal["default"]`, the `server-side-fallback-2026-07-01`
  beta, and `output_config` on `count_tokens` (mypy strict checks every call).
- Tests: the Anthropic provider runs against the real SDK over a mock HTTP transport (request body,
  headers, refusal, truncation, invalid output and error mapping); the end-to-end flow runs with
  the mock provider and a guard that fails the test on any connection to the provider. **No request
  has been sent to the real API**: the owner deferred a paid live check on 2026-12-13 (no key, no
  cost); the product works with AI off.
