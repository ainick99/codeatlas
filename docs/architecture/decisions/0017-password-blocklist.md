# ADR-0017: Source of the compromised-password blocklist

- **Status:** Accepted — approved by the owner on 2026-12-11 (proposed in Milestone 3). Refines
  the blocklist part of [ADR-0009](0009-authentication-sessions-csrf.md).
- **Date:** 2026-12-11

## Context

PRD FR-AUTH-2 and ADR-0009 require rejecting passwords "on a blocklist of common or compromised
passwords", as NIST SP 800-63B recommends. Milestone 3 implements the policy in
`codeatlas.identity.passwords`:

- at least 15 and at most 256 characters, after Unicode NFKC normalization;
- a curated list of 112 common long passwords (`identity/data/common_passwords.txt`), compared
  case-insensitively against the whole password, with and without spaces;
- pattern checks for repetition (`abcabcabc…`) and keyboard or alphabet runs (`qwertyuiop…`,
  `1234567890…`), in both directions;
- account-detail checks: the email address, its local part, the display name or the product name,
  optionally followed by digits.

The 15-character minimum already removes most entries of common breach lists, which are short. The
curated list covers the obvious long choices, but it is not a corpus of *compromised* passwords: a
long password that appeared in a breach is accepted unless it matches a pattern. That gap needs a
data source, and every source either adds a large download or a call to a third party, which the
build plan reserves for the owner.

## Options considered

1. **Keep the curated list and the pattern checks (current state).** No dependency and no network
   call; deterministic. Doesn't meet "compromised" in FR-AUTH-2 beyond the patterns.
2. **Bundle a filtered public list.** Download a large public password list once, keep entries of
   15 or more characters after normalization, and ship them in the package (sorted file or a
   compact hash set). Offline and deterministic at runtime. SecLists, the usual source, is MIT
   licensed, but some of its lists come from third parties (for example Mark Burnett's 10 million
   passwords), so each file's provenance has to be checked before redistributing it. Coverage is
   limited to that list.
3. **Pwned Passwords range API (Have I Been Pwned).** When a password is set (sign-up, reset,
   change), send the first 5 hex characters of its SHA-1 hash to
   `api.pwnedpasswords.com/range/{prefix}` and compare the returned suffixes locally
   (k-anonymity); the `Add-Padding: true` header pads each answer to 800–1,000 entries so its size
   reveals nothing. The range API is free, needs no API key or authentication and is not rate
   limited, but requires a `User-Agent`. Broadest coverage. Costs: a third-party call per password
   change (latency, availability), and the service sees that our server set *a* password at that
   moment, never which one.
4. **Host the Pwned Passwords dataset ourselves.** Same coverage as option 3 without the third
   party, but the dataset is tens of gigabytes: impractical for this project and for the
   development machine's free disk space.

## Decision

Keep option 1's checks always on, and add **option 3 behind a setting** (for example
`CODEATLAS_PASSWORD_BREACH_CHECK`), **off by default** and turned on for production after this ADR
is accepted:

- a 2-second timeout; on errors or timeouts the check **fails open** (the password is accepted),
  logs a warning and records a security event, so sign-up never depends on a third party's
  availability;
- the `Add-Padding` header and a generic `User-Agent`; nothing but the 5-character prefix leaves
  the server;
- a breached password is rejected with the reason "This password has appeared in a data breach",
  like the other policy problems;
- tests use a fake client: no network calls from the test suite.

If the owner prefers no third-party calls at all, option 2 is the fallback, after a provenance
check of the chosen file.

## Consequences

- Implementing option 3 is a small change in `identity/passwords.py` plus an HTTP client,
  scheduled at the start of Milestone 4; until it lands, the documented residual risk stands
  ([THREAT_MODEL §7](../THREAT_MODEL.md#7-accepted-and-residual-risks)).
- With the check on, setting a password takes one outbound HTTPS request longer.
- Production networking must allow outbound HTTPS to `api.pwnedpasswords.com`.

## Verification

- Have I Been Pwned API documentation (<https://haveibeenpwned.com/API/v3>) and Cloudflare's
  write-up on padding (<https://blog.cloudflare.com/pwned-passwords-padding-ft-lava-lamps-and-workers>),
  read 2026-12-11: range endpoint without authentication or rate limit, `User-Agent` required,
  5-character SHA-1 prefix, `Add-Padding: true` with padded entries carrying a count of 0.
- SecLists repository (<https://github.com/danielmiessler/SecLists>), read 2026-12-11: MIT
  license; README credits third-party sources for some password lists.
- Current behavior: `apps/backend/tests/test_passwords.py`.
