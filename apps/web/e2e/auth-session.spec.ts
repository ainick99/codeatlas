import { expect, test } from "@playwright/test";

import { callApi, SESSION_COOKIE, signUp, uniqueEmail } from "./support/api";

// Session handling in a real browser (ADR-0009; threat model T-AUTH-3, T-API-1).

test("signing up starts a session in a cookie that scripts can't read", async ({
  page,
  context,
}) => {
  await page.goto("/");
  const email = uniqueEmail("session");

  await signUp(page, email, "E2E Session");

  const cookie = (await context.cookies()).find(({ name }) => name === SESSION_COOKIE);
  expect(cookie).toMatchObject({ httpOnly: true, secure: true, sameSite: "Lax", path: "/" });
  expect(await page.evaluate(() => document.cookie)).not.toContain("codeatlas_session");
  const session = await callApi(page, "GET", "/api/v1/auth/session");
  expect(session).toMatchObject({ status: 200, body: { user: { email } } });
});

test("changes need the CSRF token, and signing out ends the session", async ({ page, context }) => {
  await page.goto("/");
  const csrfToken = await signUp(page, uniqueEmail("csrf"), "E2E CSRF");
  const rename = { body: { display_name: "Renamed" } };

  const withoutToken = await callApi(page, "PATCH", "/api/v1/me", rename);
  const withToken = await callApi(page, "PATCH", "/api/v1/me", { ...rename, csrfToken });

  expect(withoutToken).toMatchObject({ status: 403, body: { code: "csrf_token_invalid" } });
  expect(withToken).toMatchObject({ status: 200, body: { display_name: "Renamed" } });

  const signOut = await callApi(page, "POST", "/api/v1/auth/logout", { csrfToken });

  expect(signOut.status).toBe(204);
  expect((await callApi(page, "GET", "/api/v1/auth/session")).status).toBe(401);
  expect((await context.cookies()).map(({ name }) => name)).not.toContain(SESSION_COOKIE);
});

test("a sign-in posted from another site is refused", async ({ page, baseURL }) => {
  const app = new URL(baseURL ?? "http://localhost:8090");
  test.skip(app.hostname !== "localhost", "needs localhost, so 127.0.0.1 can be another site");
  const otherSite = new URL(app);
  otherSite.hostname = "127.0.0.1";
  // A page on 127.0.0.1 is cross-site to localhost: it plays the attacker's page, posting a
  // simple request the browser sends without a CORS preflight.
  await page.goto(new URL("/api/healthz", otherSite).href);
  const loginUrl = new URL("/api/v1/auth/login", app).href;
  const refused = page.waitForResponse(loginUrl);

  await page.evaluate(async (url) => {
    await fetch(url, {
      method: "POST",
      mode: "no-cors",
      credentials: "include",
      headers: { "Content-Type": "text/plain" },
      body: JSON.stringify({ email: "victim@example.test", password: "attacker-chosen-pass" }),
    });
  }, loginUrl);

  expect((await refused).status()).toBe(403);
});
