# ADR-0020: GitHub integration through a read-only GitHub App, archives and signed webhooks

- **Status:** Accepted — approved by the owner on 2026-12-17 (proposed in Milestone 9).
- **Amendment (approved by the owner on 2026-12-26, proposed in Milestone 11):** linking also records which of
  the installation's repositories the linking user can access, and only those can be listed or
  connected ([SR-01](../../security/SECURITY_REVIEW.md)).
- **Date:** 2026-12-16

## Context

Prompt 9 asks for repository connection, sync status, commit snapshots and pull request
change impact, with least privilege, protected tokens, revocation, webhook signatures and replay
protection, and without running repository code. Threat model §4.10 listed the planned
mitigations (T-GH-1 to T-GH-4). The facts below were checked against GitHub's documentation on
2026-12-15: app JWTs last at most 10 minutes; installation tokens last 1 hour and can be limited to
a subset of the app's permissions; webhook signatures are HMAC-SHA256 in `X-Hub-Signature-256`;
redeliveries keep their `X-GitHub-Delivery` ID; the setup URL's `installation_id` can be spoofed;
the zipball endpoint answers with a temporary redirect; a pull request lists at most 3,000 files.

## Decision

1. **A GitHub App, not an OAuth App.** Repository permissions: Contents, Metadata and Pull
   requests, all read-only; no account permissions. Each installation token is requested with
   exactly those three read permissions, lives in memory for one job and is never stored.
2. **Linking proves access.** Owners and admins (new permission `integrations:manage`) link
   installations through GitHub's user authorization flow with `state` (hashed, single-use,
   10 minutes, bound to the user and workspace) and PKCE S256. CodeAtlas then lists the user's
   installations of this app and links those; the user token is discarded at once. The setup
   URL's `installation_id` is never trusted.
3. **Archives, not `git`.** The worker downloads the commit's zipball. Only a redirect to an
   allowed host (`codeload.github.com` by default) over HTTPS is followed, without the token; the
   download is capped at the upload limit and goes through the same prevalidation, sandboxed
   extraction and analysis as a ZIP upload. The analyzer (0.2.1) strips GitHub's single top-level
   folder for these uploads only. No hooks, submodules, LFS or workflows can run.
4. **Webhooks are verified, de-duplicated and reduced.** The body (≤5 MiB) must match the
   HMAC-SHA256 signature (constant-time comparison) before it is parsed; the delivery ID is stored
   unique, so a replay or redelivery is answered `duplicate` and does nothing. Only the fields
   needed for routing are kept (at most 16 KB), and the worker processes them from a queue
   within the 10 seconds GitHub allows for the response. Deliveries are deleted after 7 days.
5. **One narrow exception to tenant isolation.** A webhook names an installation, not a
   workspace. The worker may read installations and connections, and update an installation's
   status, only for the installation ID set in its transaction (`app.github_installation_id`);
   everything it writes afterwards happens inside the owning workspace's context as before.
6. **Pull request impact is computed on read** from the head commit's analysis: the changed
   files GitHub reports, matched to parsed files (at most 50), followed backwards through the
   import graph with the same completeness labels as the impact view.

## Consequences

- New dependencies: PyJWT with `cryptography` (RS256 app JWTs) and `httpx2` for the GitHub
  client. Analyzer version 0.2.1.
- Without a registered app (`CODEATLAS_GITHUB_*` unset) the integration is off: the screens say
  so, the routes answer 409 and the webhook endpoint 404, and ZIP uploads work as before.
- A webhook URL must be reachable from GitHub. Locally it usually isn't, so members can import
  the latest commit and analyze a pull request by number instead.
- Uninstalling or suspending the app stops imports at once (webhook, and every job checks the
  installation's status); unlinking only removes the link in CodeAtlas.
- Owner setup steps: [docs/integrations/GITHUB.md](../../integrations/GITHUB.md).
