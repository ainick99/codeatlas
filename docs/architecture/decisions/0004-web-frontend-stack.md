# ADR-0004: Web frontend stack

- **Status:** Accepted — approved by the owner on 2026-12-11. The components row is amended by
  [ADR-0018](0018-native-html-components.md) (accepted 2026-12-12).
- **Date:** 2026-12-11

## Context

The plan prefers Next.js with TypeScript and the App Router, a consistent component system,
accessible primitives and a graph library, and asks for a polished developer-tools product rather
than an admin template. The UI is mostly an authenticated, highly interactive application (tree,
search, graph, code view) plus a public landing page.

## Options considered

1. **Next.js App Router** (chosen): plan preference, file-based routing, server rendering for the
   landing page, large ecosystem.
2. **Vite + React Router single-page app:** simpler build and runtime, no server; weaker for the
   public landing page. Kept as a fallback if Next.js adds friction.
3. **React Router framework mode (formerly Remix):** good data loading model; less aligned with the
   plan.
4. **SvelteKit:** excellent, but a different ecosystem from the plan and from the most common React
   component libraries.

## Decision

| Concern | Choice |
|---|---|
| Framework | Next.js 16 (App Router) with React 19 and TypeScript 5.9 ([ADR-0003](0003-runtime-and-toolchain-versions.md)) |
| Rendering | Landing and auth pages rendered on the server or statically; application screens are client components fetching from the same-origin API ([ADR-0005](0005-same-origin-edge-proxy.md)) |
| Styling and components | Tailwind CSS 4; shadcn/ui components copied into the repository, built on accessible primitives (Radix UI or Base UI, chosen in Milestone 7 after checking the current shadcn documentation) |
| Server state | TanStack Query 5 |
| API client | `openapi-typescript` generates types from the API's OpenAPI document; `openapi-fetch` makes typed requests; CI fails if generated types drift |
| Icons | lucide-react |
| Graph | Cytoscape.js ([ADR-0013](0013-graph-visualization.md)) |
| Tests | Vitest with Testing Library; Playwright with axe-core for end-to-end and accessibility checks |

Next.js 16 specifics that shape the code:

- No `proxy.ts` (the renamed middleware) on API paths: Next.js buffers proxied request bodies only
  up to `proxyClientMaxBodySize` (10 MB by default) and then continues with a partial body.
- `next lint` was removed in Next.js 16; linting runs through the ESLint CLI.
- Turbopack is the default bundler for `next dev` and `next build`.
- Supported browsers: Chrome, Edge and Firefox 111+, Safari 16.4+.

## Consequences

- The web app holds no secrets and makes no authorization decisions; redirects are convenience.
- Client-side data fetching keeps one data path (browser → API) instead of mixing server-side
  fetches that would need cookie forwarding.
- Next.js brings more build machinery than a plain single-page app; it is justified by the landing
  page, conventions and the plan's preference.

## Verification

- npm registry, 2026-12-10: next 16.5.1, react 19.3.1, tailwindcss 4.3.5, shadcn 4.24.1,
  @tanstack/react-query 5.108.7 (peer React 18 or 19), openapi-typescript 7.13.0,
  openapi-fetch 0.17.0, lucide-react 1.89.0, vitest 5.1.2, @playwright/test 1.65.2,
  @axe-core/playwright 4.14.1.
- Next.js 16 upgrade guide (`nextjs.org/docs/app/guides/upgrading/version-16`): Node.js and
  TypeScript minimums, browser support, Turbopack default, `next lint` removal, middleware renamed
  to proxy.
- `proxyClientMaxBodySize` reference page: 10 MB default; bodies beyond it are buffered only up to
  the limit and the request continues without an error.
