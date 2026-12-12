# Optional AI explanations: privacy, cost and configuration

CodeAtlas works fully without AI. Documentation is generated from the analysis index alone
([SYSTEM_DESIGN §11](../architecture/SYSTEM_DESIGN.md#11-documentation-generation)). AI
explanations are an optional extra, designed in [ADR-0014](../architecture/decisions/0014-optional-ai-layer.md).
This page says when code can leave the server, what leaves, what is kept, what it costs, and how
to configure it. Facts about the provider were checked against its published documentation on
2026-12-12; links below.

## When anything is sent

Nothing is sent to an AI provider unless **all** of these hold:

1. The server operator configured a provider (`CODEATLAS_AI_PROVIDER=anthropic`) **and** its key.
   With no provider, or a provider without a key, every AI control says why it's off and no
   request is made.
2. A workspace **owner** turned AI explanations on, after reading a disclosure that names the
   provider, what is sent and how it is kept, and accepting its current version. Changing what is
   sent or the retention terms is a new disclosure version, which turns AI off again until an
   owner accepts it. Enabling and disabling are recorded in the workspace audit log.
3. A **member** (not a viewer) asks for an explanation of one parsed module and confirms the same
   disclosure again in a dialog.
4. The workspace's monthly token budget has room for the request's worst case.

Nothing is sent in the background, for other modules, or when anyone just views a page.

## What is sent for one explanation

For the module being explained, and nothing else:

- its path, language, line and symbol counts, and how many files import it and it imports;
- its symbols' names, kinds, signatures, documentation comments and line ranges;
- its import statements and where they resolve, and the paths of files that import it;
- the analyzer's diagnostics for it;
- excerpts of its source code: each top-level symbol's lines (at most 60 lines each, about
  24,000 characters in total), with likely secrets replaced by `[REDACTED]`.

Secret redaction looks for private key blocks, common token formats (Anthropic, AWS, GitHub,
GitLab, Slack, Stripe, Google API keys, JSON Web Tokens), passwords in URLs, and quoted values
assigned to names like `password`, `secret`, `token` or `api_key`. **It is best effort**: secrets
in other shapes can get through. Don't enable AI for repositories that must never leave your
infrastructure.

Not sent: other files' contents, the uploaded archive, account details, member lists, and any
other workspace data.

The model gets no tools and its answer is never run. Repository text is sent as data inside a
JSON document (with `<` and `>` escaped), and the instructions say that text in the evidence
carries no authority (threat model T-AI-1).

## What the provider keeps (Anthropic, checked 2026-12-12)

- Anthropic's commercial retention policy deletes API inputs and outputs within 30 days.
- Content flagged by its automated trust and safety systems can be kept for up to 2 years, and
  data can be kept longer where the law requires.
- Its API documentation says retained data isn't used for model training without the customer's
  express permission.
- The default model, Claude Opus 5.5, isn't one of the "Covered Models" that require 30-day
  retention, so an organization with a zero-data-retention agreement can use it under that
  agreement. Structured outputs, which CodeAtlas uses, cache only the JSON schema (never prompts
  or answers) for up to 24 hours.

Sources: [API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention),
[how long organization data is stored](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data),
[Privacy Policy](https://www.anthropic.com/legal/privacy). The disclosure links to the same pages;
re-check them when the provider's terms change, and bump `DISCLOSURE_VERSION` if what users are
told changes.

## What CodeAtlas keeps

- The explanation itself, as a document labeled AI-generated, with the model that wrote it and
  the prompt version. Only statements that cite indexed evidence are stored; statements that cite
  nothing, cite evidence that wasn't provided, or name things their evidence doesn't mention are
  removed and only counted.
- For each request, a usage record: model, prompt version, status, token counts, claim counts,
  timing. Never the prompt, the evidence or the answer (NFR-PRIV-1). Usage records are meant to be
  pruned after 90 days with the other retention jobs (Milestone 11).
- Logs carry the same counts and status codes. Prompts, code and answers are never logged, and the
  provider key is never logged, sent to the browser or given to the analysis sandbox.

## Cost

Prices on 2026-12-12 ([pricing](https://platform.claude.com/docs/en/about-claude/pricing)), per
million tokens: Claude Opus 5.5 $4 input and $20 output; Claude Sonnet 5.5 $2 and $10; Claude
Haiku 5.5 $0.10 and $0.50. Thinking counts as output.

Each request is capped: input at `CODEATLAS_AI_MAX_INPUT_TOKENS` (30,000 by default, checked with
the provider's free token-counting endpoint before sending) and output, thinking included, at
`CODEATLAS_AI_MAX_OUTPUT_TOKENS` (16,000). With Opus 5.5 that bounds one request at about
$0.44 ($0.12 input + $0.32 output). A typical module's evidence is a few thousand tokens, so most
requests should cost a few cents; this is an estimate, not a measurement, because no request has
been sent to the real API yet.

Every workspace has a monthly budget (`CODEATLAS_AI_MONTHLY_TOKEN_BUDGET`, 1,000,000 tokens by
default; owners can lower it for their workspace). A request reserves its worst case before it is
sent, under a per-workspace lock, so concurrent requests can't overrun the budget. One million
tokens is at most about $20 with Opus 5.5 (all output) and usually much less. Asking again for the
same module of the same analysis returns the stored explanation at no cost.

Cheaper options, if quality holds on your repositories: `CODEATLAS_AI_EFFORT=low`, or
`CODEATLAS_AI_MODEL=claude-sonnet-5-5`. Compare on real modules before switching.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `CODEATLAS_AI_PROVIDER` | `disabled` | `disabled`, `mock` (development and demos: answers from the evidence, no network) or `anthropic` |
| `CODEATLAS_ANTHROPIC_API_KEY` | unset | The provider key. Server-side secret only: set it in `.env` locally or in the deployment's secret store; never commit it |
| `CODEATLAS_AI_MODEL` | `claude-opus-5-5` | The model asked; the model that answered is shown on each explanation |
| `CODEATLAS_AI_EFFORT` | `medium` | `low`, `medium` or `high` |
| `CODEATLAS_AI_REFUSAL_FALLBACK` | `true` | If the model declines, the provider retries on the model it recommends for that refusal category (server-side; the explanation names the model that answered) |
| `CODEATLAS_AI_TIMEOUT_SECONDS` | `120` | Per attempt; the SDK retries transient failures `CODEATLAS_AI_MAX_RETRIES` (2) times |
| `CODEATLAS_AI_MAX_INPUT_TOKENS` | `30000` | Larger evidence is refused, not truncated |
| `CODEATLAS_AI_MAX_OUTPUT_TOKENS` | `16000` | Output cap, thinking included |
| `CODEATLAS_AI_MONTHLY_TOKEN_BUDGET` | `1000000` | Per workspace, per calendar month (UTC) |

Production refuses `CODEATLAS_AI_PROVIDER=mock`. A key containing the placeholder text
`change-me` counts as missing.

### Getting a key (operator)

1. Sign in to the Claude Console, buy API credits, and create an API key in a workspace used only
   for this deployment (so its usage and limits are separate).
2. Put it in `.env` as `CODEATLAS_ANTHROPIC_API_KEY=...` and set `CODEATLAS_AI_PROVIDER=anthropic`.
   Don't paste it into chats, issues or commits.
3. Restart the API and the worker. Workspace owners then see the disclosure in workspace
   settings.

Calling the real API costs money. Try the flow with `CODEATLAS_AI_PROVIDER=mock` first.

## Limits of the safeguards

- Citations make statements checkable; they don't prove a statement reads its evidence correctly.
  Explanations say so, and they're labeled AI-generated everywhere, including exports.
- Redaction is best effort (see above).
- Repository text can still sway an explanation's wording, even though it can't add evidence,
  tools or actions.
