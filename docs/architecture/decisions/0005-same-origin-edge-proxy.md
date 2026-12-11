# ADR-0005: Same-origin routing through an edge reverse proxy

- **Status:** Accepted — approved by the owner on 2026-12-11. The development topology (Caddy
  forwarding `/api/*` to a uvicorn process on the host, port 8080) is superseded by
  [ADR-0016](0016-backend-in-containers-for-development.md); routing for production is unchanged.
- **Date:** 2026-12-11

## Context

Authentication uses first-party session cookies with CSRF protection ([ADR-0009](0009-authentication-sessions-csrf.md)).
Users upload archives of up to 50 MiB. The web app (Next.js) and the API (FastAPI) are separate
processes. Development should mirror production routing to avoid "works locally" surprises.

## Options considered

1. **Separate origins** (`app.example.com` and `api.example.com`) with CORS and credentials:
   workable, but needs careful CORS and cookie-domain configuration and preflights on every write.
2. **Next.js rewrites or `proxy.ts` forwarding `/api`:** puts uploads through Next.js, which
   buffers proxied bodies only up to 10 MB by default and then passes a partial body on; also
   couples API availability to the web process.
3. **Edge reverse proxy in front of both** (chosen): `/api/*` goes to the API, everything else to
   the web app.
4. Same as 3 with Nginx or Traefik instead of Caddy: equally capable; Caddy's automatic HTTPS and
   short configuration suit a small deployment.

## Decision

- **Caddy 2** is the edge in development (a Docker Compose service on port 8080 that forwards to the
  host's `next dev` and `uvicorn` through `host.docker.internal`) and in production (with automatic
  HTTPS).
- Responsibilities: route by path; cap request bodies (upload route slightly above 50 MiB, small
  limit elsewhere); set or forward `X-Request-ID`; add baseline security headers (HSTS in
  production); access logs without request bodies.
- The browser only ever talks to one origin. The web app never proxies API traffic.

## Consequences

- Cookies are first-party and `SameSite=Lax` works without exceptions; no CORS configuration.
- Uploads stream from Caddy straight to the API.
- Development needs Docker running for Caddy, which it needs anyway for PostgreSQL.
- To verify in Milestone 2: `host.docker.internal` from Docker Desktop on this Windows machine, and
  Next.js hot reload (WebSocket) through Caddy.

## Verification

- Docker Hub, 2026-12-11: `caddy:2.11.9-alpine` is the newest Alpine tag.
- Next.js `proxyClientMaxBodySize` documentation, read 2026-12-11.
