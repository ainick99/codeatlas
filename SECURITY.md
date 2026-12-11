# Security policy

## Status

CodeAtlas Cloud Studio is under active development and has no released or deployed version yet.
The security design is documented in the [threat model](docs/architecture/THREAT_MODEL.md).

## Reporting a vulnerability

Please don't open a public issue for security problems. Once the repository is published, use
GitHub's private vulnerability reporting for this repository ("Report a vulnerability" on the
Security tab). Include steps to reproduce and the impact you expect. You'll get an
acknowledgement, and fixes are recorded in `docs/security/`.

## Security expectations for contributors

- Uploaded repositories are untrusted input: they're parsed statically in a sandboxed process and
  never executed ([ADR-0010](docs/architecture/decisions/0010-sandboxed-untrusted-input.md)).
- Every workspace-owned record is isolated by workspace in the application and in PostgreSQL
  row-level security ([ADR-0008](docs/architecture/decisions/0008-tenant-isolation-rls.md)).
- Secrets come from the environment or a secret store, never from the repository; logs never
  contain source code, passwords, tokens or AI prompts.
- Repository content shown in the UI is always rendered as text, never as HTML.
- AI features are off by default and send nothing to a provider without a workspace owner's
  explicit opt-in ([ADR-0014](docs/architecture/decisions/0014-optional-ai-layer.md)).
