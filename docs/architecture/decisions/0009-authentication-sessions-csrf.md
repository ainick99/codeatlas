# ADR-0009: Authentication, sessions and CSRF protection

- **Status:** Accepted — approved by the owner on 2026-12-11
- **Date:** 2026-12-11

## Context

The MVP needs sign-up, sign-in, sign-out, password reset and a profile, with secure password
hashing, safe sessions, CSRF protection, rate limits and account recovery (plan, Prompt 3). The
browser and API share one origin ([ADR-0005](0005-same-origin-edge-proxy.md)). The API, not the web
app, is the authority.

## Options considered

1. **Server-side opaque sessions in PostgreSQL** (chosen): instant revocation, no token parsing on
   the client, simple to reason about.
2. **JWT access and refresh tokens:** stateless verification, but revocation needs a denylist, and
   storing tokens in JavaScript-readable storage invites theft through XSS.
3. **Auth.js in Next.js:** frontend-centric; the FastAPI authority would still need to verify its
   sessions.
4. **Hosted identity (Auth0, Clerk, WorkOS and similar):** fast and feature-rich (MFA, SSO), but an
   external dependency with cost, and it demonstrates less of the security engineering this
   portfolio is meant to show. A reasonable choice for a commercial launch.
5. **fastapi-users:** generic user management; workspaces, roles and our CSRF model would still be
   custom.

## Decision

**Passwords**
- Argon2id through argon2-cffi, starting at OWASP's minimum configuration (m = 19 MiB, t = 2,
  p = 1) and raised after benchmarking on the production host; hashes upgraded on sign-in when
  parameters change.
- Policy per NIST SP 800-63B (August 2025): at least 15 characters because passwords are the
  single factor here; up to 256 accepted (NIST asks for at least 64); no composition rules; every
  new password checked against a blocklist of common and compromised passwords, with the reason
  shown when rejected.

**Sessions**
- 256-bit random token in a cookie: `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`, named with the
  `__Host-` prefix in production. The database stores only its SHA-256.
- New session on every sign-in; idle expiry 72 hours, absolute 14 days; sign-out revokes the row;
  password change revokes other sessions; password reset revokes all.
- Roles are never stored in the session; they are read per request.

**CSRF**
- Synchronizer token, as OWASP recommends for stateful applications: the token is
  `HMAC-SHA256(csrf_key, session_id)`, so it is bound to the session and needs no storage. The API
  returns it from `GET /auth/session` and on sign-in; the web app sends it in `X-CSRF-Token` on
  every unsafe request; comparison is constant-time.
- Fetch Metadata check (`Sec-Fetch-Site` must be `same-origin`) with the mandatory fallback to an
  exact `Origin` check when the header is absent; requests with neither are rejected for unsafe
  methods. This also protects sign-in and sign-up against login CSRF.
- `SameSite=Lax` as defense in depth; no state changes on GET.

**Rate limiting and recovery**
- PostgreSQL counters per account and per client IP for sign-in, sign-up, reset and verification
  requests; progressive delays; generic error messages. NIST's ceiling of 100 consecutive failures
  per authenticator is an upper bound; our limits are far lower.
- Reset: request answers identically for unknown emails; email sent asynchronously through the
  outbox (no timing signal); the worker creates the single-use token (SHA-256 at rest, 30 minutes)
  and puts it in the link's URL fragment; links use the configured public base URL, never the
  request's `Host`.
- Email verification follows the same token pattern (24 hours).
- Email goes through an SMTP abstraction; development uses Mailpit.

## Consequences

- Security-critical code is ours, so it gets thorough tests (PRD AC-4, AC-5; threat model §4.1).
- No MFA, passkeys or SSO in the MVP; passkeys are the recommended next step.
- Sign-up still reveals that an email is registered (accepted residual risk, rate limited).
- To verify in Milestone 3: browser behavior of `Secure` and `__Host-` cookies on
  `http://localhost`, or serving development over HTTPS through Caddy.

## Verification

- OWASP Password Storage Cheat Sheet, read 2026-12-11 (Argon2id parameters).
- OWASP CSRF Prevention Cheat Sheet, read 2026-12-11 ("Stateful software should use the
  synchronizer token pattern"; Fetch Metadata requires an Origin fallback; SameSite is defense in
  depth).
- NIST SP 800-63B (August 26, 2025 edition), read 2026-12-11 (length, composition, blocklist,
  rate-limiting requirements).
- PyPI, 2026-12-10: argon2-cffi 25.1.0, argon2-cffi-bindings 26.2.0 (wheels for Python 3.14).
- Docker Hub, 2026-12-10: `axllent/mailpit` v1.34.1.
