import { expect, test, type Page } from "@playwright/test";
import { adminEn, adminRu } from "../../src/admin/translations";

const broadcastPhrase = "ОТПРАВИТЬ ВСЕМ";
const password = "Admin browser synthetic phrase 2026";

async function signIn(page: Page, email: string, english: boolean) {
  const login = english ? "Sign in" : "Войти";
  const guestLogin = english ? "Sign in to the diary" : "Войти в дневник";
  await page.goto("/");
  await expect(page.getByRole("button", { name: /^(Sign in to the diary|Войти в дневник)$/ })).toBeVisible();
  if (!await page.getByRole("button", { name: guestLogin, exact: true }).count()) {
    await page.getByRole("button", { name: "RU / EN" }).click();
  }
  await page.getByRole("button", { name: guestLogin, exact: true }).click();
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel(english ? "Password" : "Пароль", { exact: true }).fill(password);
  await page.getByRole("button", { name: login, exact: true }).click();
}

async function fitsViewport(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    page.viewportSize()!.width,
  );
}

test("canceling a mail preview returns focus to the composer opener", async ({
  page, request, baseURL, isMobile,
}) => {
  const seed = await request.post("/api/__synthetic__/admin", {
    headers: { Origin: new URL(baseURL!).origin },
  });
  expect(seed.ok()).toBeTruthy();
  const { owner_email, target_email } = await seed.json() as { owner_email: string; target_email: string };
  const labels = isMobile ? adminRu : adminEn;
  await signIn(page, owner_email, !isMobile);
  await page.getByRole("link", { name: labels.title, exact: true }).click();
  await expect(page.getByText(labels.captcha_successful, { exact: true })).toBeVisible();

  const broadcast = page.getByRole("button", { name: labels.broadcastNew, exact: true });
  await broadcast.click();
  await cancelPreview(page, labels);
  await expect.soft(broadcast).toBeFocused();

  await page.getByRole("link", { name: labels.users, exact: true }).click();
  await page.getByRole("link", { name: target_email, exact: true }).click();
  const single = page.getByRole("button", { name: labels.singleNew, exact: true });
  await single.click();
  await cancelPreview(page, labels);
  await expect.soft(single).toBeFocused();
});

test("captcha script failure preserves login input without starting the mutation", async ({
  page, request, baseURL, isMobile,
}) => {
  const seed = await request.post("/api/__synthetic__/admin", {
    headers: { Origin: new URL(baseURL!).origin },
  });
  expect(seed.ok()).toBeTruthy();
  const { owner_email } = await seed.json() as { owner_email: string };
  let loginRequests = 0;
  page.on("request", req => { if (req.url().endsWith("/auth/login")) loginRequests++; });
  await page.route("**/api/v1/auth/captcha", route => route.fulfill({
    json: { mode: "smartcaptcha", site_key: "synthetic-public" },
  }));
  await page.route("https://smartcaptcha.cloud.yandex.ru/**", route => route.abort());
  await signIn(page, owner_email, !isMobile);
  await expect(page.getByRole("alert")).toContainText(
    isMobile ? "Проверка временно недоступна" : "Verification is temporarily unavailable",
  );
  await expect(page.getByLabel("Email", { exact: true })).toHaveValue(owner_email);
  await expect(page.getByLabel(isMobile ? "Пароль" : "Password", { exact: true })).toHaveValue(password);
  expect(loginRequests).toBe(0);
  await fitsViewport(page);
});

async function cancelPreview(page: Page, labels: typeof adminEn) {
  await page.getByLabel(labels.subject).fill("Synthetic canceled subject");
  await page.getByLabel(labels.body).fill("Synthetic canceled body");
  await page.getByRole("button", { name: labels.preview, exact: true }).click();
  await expect(page.getByRole("heading", { name: labels.preview, exact: true })).toBeFocused();
  const cancel = page.getByRole("button", { name: /^(Cancel|Отменить)$/ });
  await cancel.focus();
  await cancel.press("Enter");
}

test("the user list shows elevated roles and retains the PDF filter after editing a card", async ({
  page, request, baseURL, isMobile,
}) => {
  const headers = { Origin: new URL(baseURL!).origin };
  const elevated = await request.post("/api/__synthetic__/admin", { headers });
  const ordinary = await request.post("/api/__synthetic__/admin", { headers });
  expect(elevated.ok() && ordinary.ok()).toBeTruthy();
  const { owner_email, target_email: adminEmail } = await elevated.json() as {
    owner_email: string; target_email: string;
  };
  const { target_email: userEmail } = await ordinary.json() as { target_email: string };
  const labels = isMobile ? adminRu : adminEn;
  await signIn(page, owner_email, !isMobile);
  await page.getByRole("link", { name: labels.title, exact: true }).click();
  await page.getByRole("link", { name: labels.users, exact: true }).click();
  await page.getByRole("link", { name: adminEmail, exact: true }).click();
  await page.getByRole("button", { name: labels.grantAdmin, exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(labels.password).fill(password);
  await dialog.getByRole("button", { name: labels.grantAdmin }).click();
  await expect(page.getByRole("button", { name: labels.revokeAdmin })).toBeVisible();
  const back = page.getByRole("link", { name: labels.allUsers });
  await back.click();

  const rows = page.getByRole("listitem");
  const ownerRow = rows.filter({ has: page.getByRole("link", { name: owner_email, exact: true }) });
  const adminRow = rows.filter({ has: page.getByRole("link", { name: adminEmail, exact: true }) });
  const userRow = rows.filter({ has: page.getByRole("link", { name: userEmail, exact: true }) });
  await expect(ownerRow.getByText(labels.roles.owner, { exact: true })).toBeVisible();
  await expect(adminRow.getByText(labels.roles.admin, { exact: true })).toBeVisible();
  await expect(userRow.getByText(labels.roles.user, { exact: true })).toHaveCount(0);
  await page.getByLabel(labels.sort).selectOption("role");
  await expect(rows.first().getByText(labels.roles.owner, { exact: true })).toBeVisible();
  await page.getByLabel(labels.order).selectOption("asc");
  // При возрастании владельцы могут оказаться на следующих страницах.
  const elevatedRole = page.getByText(labels.roles.owner, { exact: true })
    .or(page.getByText(labels.roles.admin, { exact: true }));
  await expect(rows.first().filter({ hasNot: elevatedRole })).toBeVisible();
  await fitsViewport(page);

  const search = page.getByRole("searchbox", { name: labels.search });
  await search.fill(userEmail);
  await page.getByRole("button", { name: labels.find, exact: true }).click();
  await expect(rows).toHaveCount(1);
  const filter = page.getByRole("checkbox", { name: labels.quotaExemptOnly });
  await expect(filter).not.toBeChecked();
  await filter.press("Space");
  await expect(page.getByText(labels.noUsers)).toBeVisible();
  await filter.press("Space");
  await userRow.getByRole("link").click();
  await page.getByRole("button", { name: labels.grantQuota }).click();
  await expect(page.getByRole("button", { name: labels.revokeQuota })).toBeVisible();
  await back.click();
  await filter.press("Space");
  await expect(userRow).toBeVisible();
  await userRow.getByRole("link").click();
  await page.getByRole("button", { name: labels.revokeQuota }).click();
  await expect(page.getByRole("button", { name: labels.grantQuota })).toBeVisible();
  await back.click();
  await expect(filter).toBeChecked();
  await expect(search).toHaveValue(userEmail);
  await expect(page.getByLabel(labels.sort)).toHaveValue("role");
  await expect(page.getByText(labels.noUsers)).toBeVisible();
  await fitsViewport(page);
});

test("admin screens, protected account changes and loss of the broadcast response", async ({
  page, request, baseURL, isMobile,
}) => {
  const headers = { Origin: new URL(baseURL!).origin };
  const seed = await request.post("/api/__synthetic__/admin", { headers });
  expect(seed.ok()).toBeTruthy();
  const { owner_email, target_email, target_id } = await seed.json() as { owner_email: string; target_email: string; target_id: string };
  const labels = isMobile ? adminRu : adminEn;
  await signIn(page, owner_email, !isMobile);
  await page.getByRole("link", { name: labels.title, exact: true }).click();
  await expect(page.getByRole("heading", { name: labels.overview, exact: true })).toBeFocused();
  await expect(page.getByText(labels.total, { exact: true })).toBeVisible();
  await fitsViewport(page);

  await page.getByRole("link", { name: labels.users, exact: true }).click();
  const search = page.getByRole("searchbox", { name: labels.search });
  const find = page.getByRole("button", { name: labels.find, exact: true });
  await search.fill(target_email.toUpperCase());
  expect((await search.boundingBox())!.width).toBeGreaterThan((await find.boundingBox())!.width);
  await find.click();
  await expect(page.getByRole("link", { name: target_email })).toBeVisible();
  await page.getByLabel(labels.sort).selectOption("measurements");
  await page.getByLabel(labels.order).selectOption("asc");
  await page.getByRole("link", { name: target_email }).click();
  await expect(page.getByRole("heading", { name: labels.card })).toBeVisible();
  await expect(page.getByText(target_id, { exact: true })).toBeVisible();
  await expect(page.getByText("2", { exact: true })).toBeVisible();
  await fitsViewport(page);

  await page.getByRole("button", { name: labels.grantQuota }).click();
  await expect(page.getByRole("button", { name: labels.revokeQuota })).toBeVisible();
  const grant = page.getByRole("button", { name: labels.grantAdmin, exact: true });
  await grant.click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: /^(Cancel|Отменить)$/ }).click();
  await expect(grant).toBeFocused();
  await grant.click();
  await expect(dialog.getByText(target_id)).toBeVisible();
  await expect(dialog.getByRole("button", { name: labels.grantAdmin })).toBeDisabled();
  await dialog.getByLabel(labels.password).fill(password);
  await dialog.getByRole("button", { name: labels.grantAdmin }).click();
  await expect(page.getByRole("button", { name: labels.revokeAdmin })).toBeVisible();
  await expect(page.getByRole("button", { name: labels.delete, exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: labels.revokeAdmin }).click();
  await dialog.getByLabel(labels.password).fill(password);
  await dialog.getByRole("button", { name: labels.revokeAdmin }).click();

  await page.getByRole("button", { name: labels.singleNew }).click();
  await page.getByLabel(labels.subject).fill("Synthetic single subject");
  await page.getByLabel(labels.body).fill("Synthetic single body");
  await page.getByRole("button", { name: labels.preview, exact: true }).click();
  await expect(page.getByText(target_email, { exact: true }).last()).toBeVisible();
  const username = page.locator('input[autocomplete="username"]');
  await expect(username).toHaveCount(0);
  await page.getByRole("button", { name: labels.send, exact: true }).click();
  await expect(page.getByText(labels.pending, { exact: true })).toBeVisible();

  await page.getByRole("button", { name: labels.delete, exact: true }).click();
  await dialog.getByLabel(labels.password).fill(password);
  await expect(dialog.getByRole("button", { name: labels.delete, exact: true })).toBeDisabled();
  await dialog.getByLabel(labels.deleteConfirm).check();
  await dialog.getByRole("button", { name: labels.delete, exact: true }).click();
  await expect(page.getByText(labels.deleted)).toBeVisible();
  await expect(page.getByRole("link", { name: target_email })).toHaveCount(0);

  await page.getByRole("link", { name: labels.overview, exact: true }).click();
  await page.getByRole("button", { name: labels.broadcastNew }).click();
  await page.getByLabel(labels.subject).fill("Synthetic broadcast subject");
  await page.getByLabel(labels.body).fill("Synthetic broadcast body");
  await page.getByRole("button", { name: labels.preview, exact: true }).click();
  await expect(username).toHaveValue(owner_email);
  await expect(username).toBeHidden();
  let id = "";
  await page.route("**/api/v1/admin/mail/confirm", async route => {
    const fields = Object.keys(route.request().postDataJSON());
    expect(fields).not.toContain("username");
    expect(fields).not.toContain("email");
    const response = await route.fetch();
    expect(response.ok()).toBeTruthy();
    id = (await response.json()).operation.id;
    await route.abort("failed");
  });
  const send = page.getByRole("button", { name: /^(Send to \d+ users|Отправить \d+ пользователям)$/ });
  await expect(send).toBeDisabled();
  const phrase = page.getByLabel(labels.phrase.replace("{{phrase}}", broadcastPhrase));
  await expect(phrase).toHaveValue("");
  await phrase.fill(owner_email);
  await page.getByLabel(labels.password).fill(password);
  await expect(send).toBeDisabled();
  await phrase.fill(broadcastPhrase);
  await send.click();
  await expect(page.getByText(labels.mailUnconfirmed)).toBeVisible();
  expect(id).toBeTruthy();
  await page.reload();
  const broadcast = page.getByRole("region", { name: labels.broadcast, exact: true });
  await expect(broadcast.getByText(id, { exact: true })).toBeVisible();
  await expect(broadcast.getByRole("button", { name: labels.broadcastNew })).toBeDisabled();
  const delivered = await request.post(`/api/__synthetic__/admin/drain/${id}`, { headers });
  const drained = await delivered.json();
  expect(drained.jobs).toBeGreaterThan(0);
  const deliveryResult = await page.request.get(`/api/v1/admin/mail/${id}`);
  expect(deliveryResult.ok()).toBeTruthy();
  expect((await deliveryResult.json()).mail.pending).toBe(0);
  await expect(broadcast.getByText(labels.acceptedHelp)).toBeVisible({ timeout: 12_000 });
  await expect(broadcast.getByRole("button", { name: labels.broadcastNew })).toBeEnabled();
  await fitsViewport(page);
  await expect(page.getByRole("region", { name: labels.journal })).toBeVisible();
});
