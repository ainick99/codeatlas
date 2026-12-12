import { type NextRequest, NextResponse } from "next/server";

// Content-Security-Policy with a fresh nonce per page request (threat model T-WEB-1). Next.js
// reads the nonce from this header and puts it on its own scripts, so only those run: an
// injected <script> has no nonce. API paths are excluded: the API sets its own headers, and
// Next.js would buffer proxied request bodies (ADR-0004).
export function proxy(request: NextRequest) {
  const nonce = btoa(crypto.randomUUID());
  const development = process.env.NODE_ENV === "development";
  const policy = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${development ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'", // style attributes (progress bars, graph sizing)
    "img-src 'self' data: blob:",
    "font-src 'self'",
    `connect-src 'self'${development ? " ws: wss:" : ""}`,
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");

  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = {
  matcher: [
    {
      source: "/((?!api/|_next/static|_next/image|favicon.ico|healthz).*)",
      missing: [{ type: "header", key: "next-router-prefetch" }],
    },
  ],
};
