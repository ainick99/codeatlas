import { type APIRequestContext, expect, type Page } from "@playwright/test";

// Shared helpers for the end-to-end specs. Accounts are created fresh for every test with
// unique addresses, so specs run in parallel and against a database that already has data.

export const PASSWORD = "violet-anchor-planet-river-42";
export const NEW_PASSWORD = "copper-meadow-lantern-orbit-77";
// The local stack sets Secure session cookies, which carry the __Host- prefix (ADR-0009).
export const SESSION_COOKIE = "__Host-codeatlas_session";

const MAILPIT_URL = process.env.E2E_MAILPIT_URL ?? "http://localhost:8025";

export function uniqueEmail(label: string): string {
  const suffix = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  return `e2e-${label}-${suffix}@example.test`;
}

export interface ApiResult<Body = Record<string, unknown> | null> {
  status: number;
  body: Body;
}

interface ApiOptions {
  body?: unknown;
  csrfToken?: string;
}

/**
 * Calls the API with fetch from inside the page, so the API sees what a real browser sends:
 * its cookies, its Origin header and its Fetch Metadata (Sec-Fetch-*) headers.
 */
export async function callApi<Body = Record<string, unknown> | null>(
  page: Page,
  method: string,
  path: string,
  { body, csrfToken }: ApiOptions = {},
): Promise<ApiResult<Body>> {
  return page.evaluate<ApiResult<Body>, ApiOptions & { method: string; path: string }>(
    async (request) => {
      const headers: Record<string, string> = {};
      if (request.body !== undefined) headers["Content-Type"] = "application/json";
      if (request.csrfToken) headers["X-CSRF-Token"] = request.csrfToken;
      const response = await fetch(request.path, {
        method: request.method,
        headers,
        body: request.body === undefined ? undefined : JSON.stringify(request.body),
      });
      const text = await response.text();
      return {
        status: response.status,
        body: (text ? JSON.parse(text) : null) as Body,
      };
    },
    { method, path, body, csrfToken },
  );
}

export async function signUp(page: Page, email: string, displayName: string): Promise<string> {
  const response = await callApi(page, "POST", "/api/v1/auth/signup", {
    body: { email, display_name: displayName, password: PASSWORD },
  });
  expect(response.status, JSON.stringify(response.body)).toBe(201);
  const csrfToken = response.body?.csrf_token;
  expect(typeof csrfToken).toBe("string");
  return String(csrfToken);
}

interface MailpitSearch {
  messages: { ID: string }[];
}

interface MailpitMessage {
  Text: string;
}

/** Waits until the worker has delivered an email to Mailpit and returns the token in its link. */
export async function emailedToken(
  request: APIRequestContext,
  to: string,
  kind: "reset-password" | "verify-email" | "invite",
): Promise<string> {
  const link = new RegExp(`/${kind}#token=([A-Za-z0-9_-]+)`);
  let token = "";
  await expect
    .poll(
      async () => {
        const search = await request.get(`${MAILPIT_URL}/api/v1/search`, {
          params: { query: `to:"${to}"` },
        });
        const { messages } = (await search.json()) as MailpitSearch;
        for (const { ID } of messages) {
          const message = await request.get(`${MAILPIT_URL}/api/v1/message/${ID}`);
          const match = link.exec(((await message.json()) as MailpitMessage).Text);
          if (match?.[1]) {
            token = match[1];
            return true;
          }
        }
        return false;
      },
      { message: `no ${kind} email for ${to}`, timeout: 30_000 },
    )
    .toBe(true);
  return token;
}

/** Sends raw bytes from inside the page, as the upload form will (ADR-0010 intake). */
export async function uploadArchive(
  page: Page,
  path: string,
  archive: Uint8Array,
  csrfToken: string,
): Promise<ApiResult> {
  return page.evaluate(
    async (request) => {
      const response = await fetch(request.path, {
        method: "POST",
        headers: { "Content-Type": "application/zip", "X-CSRF-Token": request.csrfToken },
        body: new Uint8Array(request.bytes),
      });
      const text = await response.text();
      return {
        status: response.status,
        body: text ? (JSON.parse(text) as Record<string, unknown>) : null,
      };
    },
    { path, csrfToken, bytes: Array.from(archive) },
  );
}

/** Fails if anything sticks out past the screen edge, outside boxes that scroll on their own. */
export async function expectFitsWidth(page: Page, name: string) {
  await page.waitForLoadState("networkidle");
  const tooWide = await page.evaluate(() =>
    [...document.querySelectorAll("body *")]
      .filter((element) => element.getBoundingClientRect().right > window.innerWidth + 1)
      .filter((element) => !element.parentElement?.closest("[class*=overflow-]"))
      .slice(0, 5)
      .map((element) => `${element.tagName} ${element.getAttribute("class") ?? ""}`.trim()),
  );
  expect(tooWide, `${name} is wider than the screen`).toEqual([]);
}
