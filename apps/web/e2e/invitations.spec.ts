import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

import {
  callApi,
  emailedToken,
  expectFitsWidth,
  PASSWORD,
  signUp,
  uniqueEmail,
} from "./support/api";

// Team access (PRD J9) through the real worker and SMTP server: an owner invites by email, the
// invited person creates an account from the link and joins with the invited role.

async function expectAccessible(page: Page, name: string) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  const blocking = results.violations
    .filter((violation) => violation.impact === "serious" || violation.impact === "critical")
    .map((violation) => ({ rule: violation.id, nodes: violation.nodes.map((n) => n.target) }));
  expect(blocking, `accessibility violations on ${name}`).toEqual([]);
}

test("an owner invites a viewer, who signs up from the email and joins", async ({
  page,
  browser,
  request,
}) => {
  test.setTimeout(120_000);
  const owner = uniqueEmail("inviter");
  const guest = uniqueEmail("invited");
  await page.goto("/");
  await signUp(page, owner, "E2E Inviter");
  const token = await emailedToken(request, owner, "verify-email");
  await callApi(page, "POST", "/api/v1/auth/email/verify", { body: { token } });
  const workspaces = await callApi<{ id: string }[]>(page, "GET", "/api/v1/orgs");
  const workspace = workspaces.body[0]?.id ?? "";

  await page.goto(`/w/${workspace}/settings`);
  const invite = page.getByRole("form", { name: "Invite someone" });
  await invite.getByLabel("Email").fill(guest);
  await invite.getByLabel("Role").selectOption("viewer");
  await invite.getByRole("button", { name: "Send invitation" }).click();
  await expect(page.getByRole("list", { name: "Open invitations" })).toContainText(guest);
  await expectAccessible(page, "the members settings");
  const desktop = page.viewportSize();
  await page.setViewportSize({ width: 375, height: 812 });
  await expectFitsWidth(page, "the members settings on a phone");
  if (desktop) await page.setViewportSize(desktop);

  const invitation = await emailedToken(request, guest, "invite");
  const context = await browser.newContext();
  const visitor = await context.newPage();
  const requested: string[] = [];
  visitor.on("request", (sent) => requested.push(sent.url()));
  await visitor.goto(`/invite#token=${invitation}`);
  await visitor.getByRole("button", { name: "Create an account" }).click();
  await visitor.getByLabel("Name").fill("E2E Invited");
  await visitor.getByLabel("Email").fill(guest);
  await visitor.getByLabel("Password").fill(PASSWORD);
  await visitor.getByRole("button", { name: "Create account" }).click();
  await expect(visitor.getByText("E2E Inviter's workspace")).toBeVisible();
  await expectAccessible(visitor, "the invitation");
  await visitor.getByRole("button", { name: "Join the workspace" }).click();
  await expect(visitor).toHaveURL(new RegExp(`/w/${workspace}$`));
  const joined = await callApi(visitor, "GET", `/api/v1/orgs/${workspace}`);
  expect(joined.body).toMatchObject({ role: "viewer" });
  // The token travels only in the fragment and request bodies, never in a requested URL.
  expect(requested.filter((url) => new URL(url).search.includes(invitation))).toEqual([]);
  await context.close();

  await page.reload();
  await expect(page.getByRole("list", { name: "Members" })).toContainText(guest);
  await expect(page.getByRole("list", { name: "Open invitations" })).toHaveCount(0);
});
