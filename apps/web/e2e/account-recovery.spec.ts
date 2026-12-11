import { expect, test } from "@playwright/test";

import { callApi, emailedToken, NEW_PASSWORD, PASSWORD, signUp, uniqueEmail } from "./support/api";

// Account recovery through the real worker and SMTP server (Mailpit): PRD FR-AUTH-5, FR-AUTH-8.

test("a forgotten password is reset with the emailed link", async ({ page, request }) => {
  await page.goto("/");
  const email = uniqueEmail("recovery");
  await signUp(page, email, "E2E Recovery");

  const forgot = await callApi(page, "POST", "/api/v1/auth/password/forgot", { body: { email } });
  expect(forgot.status).toBe(202);
  const token = await emailedToken(request, email, "reset-password");
  const reset = await callApi(page, "POST", "/api/v1/auth/password/reset", {
    body: { token, new_password: NEW_PASSWORD },
  });

  expect(reset.status).toBe(204);
  // A reset signs out every session, this one included.
  expect((await callApi(page, "GET", "/api/v1/auth/session")).status).toBe(401);
  const login = (password: string) =>
    callApi(page, "POST", "/api/v1/auth/login", { body: { email, password } });
  expect((await login(PASSWORD)).status).toBe(401);
  expect((await login(NEW_PASSWORD)).status).toBe(200);
});

test("the sign-up email verifies the address", async ({ page, request }) => {
  await page.goto("/");
  const email = uniqueEmail("verify");
  await signUp(page, email, "E2E Verify");
  expect((await callApi(page, "GET", "/api/v1/me")).body).toMatchObject({ email_verified: false });

  const token = await emailedToken(request, email, "verify-email");
  const verify = await callApi(page, "POST", "/api/v1/auth/email/verify", { body: { token } });

  expect(verify.status).toBe(204);
  expect((await callApi(page, "GET", "/api/v1/me")).body).toMatchObject({ email_verified: true });
});
