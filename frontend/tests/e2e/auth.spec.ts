import { expect, test } from "@playwright/test";

test("форма регистрации целиком видна на Full HD", async ({ page, isMobile }) => {
  test.skip(isMobile, "На телефоне форма остаётся доступной обычной прокруткой.");

  // Высота области страницы на Full HD с видимой панелью браузера.
  await page.setViewportSize({ width: 1920, height: 960 });
  await page.goto("/?action=registration&language=ru");
  const panel = page.locator(".panel").filter({
    has: page.getByRole("heading", { name: "Создать аккаунт", exact: true }),
  });
  await expect(panel.getByRole("button", { name: "Создать аккаунт", exact: true })).toBeVisible();
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  await expect(panel).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => document.documentElement.scrollHeight <= innerHeight)).toBe(true);
});

test("регистрация, перезагрузка кода, профиль и повторный вход", async ({
  page,
  request,
}) => {
  await page.route("**/*", async (route) => {
    if (new URL(route.request().url()).hostname === "127.0.0.1")
      await route.continue();
    else await route.abort();
  });
  await page.goto("/");
  await expect(
    page.getByRole("button", { name: /^(Создать аккаунт|Create account)$/ }),
  ).toBeVisible();
  // Локаль выбирается настоящим переключателем.
  if (
    await page
      .getByRole("button", { name: "Create account", exact: true })
      .count()
  ) {
    await page.getByRole("button", { name: "RU / EN" }).click();
  }
  await page
    .getByRole("button", { name: "Создать аккаунт", exact: true })
    .click();
  const email = `browser-${crypto.randomUUID()}@example.invalid`;
  const password = "😀🙃éÉ".repeat(4);
  const shortPassword = [...password].slice(0, -1).join("");
  const passwordInput = page.getByLabel("Пароль", { exact: true });
  const confirmationInput = page.getByLabel("Повторите пароль", { exact: true });
  const emailInput = page.getByLabel("Email", { exact: true });
  await emailInput.fill("иван@example.invalid");
  await passwordInput.fill(password);
  await confirmationInput.fill(password);
  await expect(page.getByRole("checkbox", { name: "Принимаю условия сервиса «ПикДневник»" })).not.toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Даю согласие на обработку моих данных" })).not.toBeChecked();
  const unicodeWarning = page.getByText("До @ используйте латинские буквы, цифры или допустимые знаки.");
  await expect(unicodeWarning).toBeHidden();
  await page.getByRole("button", { name: "Создать аккаунт", exact: true }).click();
  await expect(unicodeWarning).toBeVisible();
  await expect(emailInput).toBeFocused();
  await expect(page.getByText("Чтобы создать аккаунт, примите условия сервиса «ПикДневник».")).toBeVisible();
  await expect(page.getByText("Для регистрации нужно согласие на обработку данных.")).toBeVisible();
  await emailInput.fill(email);
  await page.getByRole("checkbox", { name: "Принимаю условия сервиса «ПикДневник»" }).check();
  await page.getByRole("checkbox", { name: "Даю согласие на обработку моих данных" }).check();
  await passwordInput.fill(shortPassword);
  await confirmationInput.fill(shortPassword);
  await page.getByRole("button", { name: "Создать аккаунт", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Используйте хотя бы 5 разных символов");
  await expect(passwordInput).toBeFocused();
  await passwordInput.fill(password);
  await confirmationInput.fill(password);
  await page.route("**/api/v1/auth/registration", async (route) => {
    const body = route.request().postDataJSON();
    await route.continue({
      postData: { ...body, confirmation: { ...body.confirmation, consent_version: "outdated" } },
    });
  }, { times: 1 });
  const rejected = page.waitForResponse(response => response.url().endsWith("/auth/registration"));
  await page.getByRole("button", { name: "Создать аккаунт", exact: true }).click();
  expect((await rejected).status()).toBe(409);
  await expect(page.getByRole("alert")).toContainText("Документы обновились.");
  await expect(page.getByLabel("Email", { exact: true })).toHaveValue(email);

  await page
    .getByRole("button", { name: "Создать аккаунт", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Проверьте почту", exact: true }),
  ).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Проверьте почту", exact: true }),
  ).toBeVisible();
  const mail = await request.post("/api/__synthetic__/mailbox", {
    data: { email },
    headers: { Origin: new URL(page.url()).origin },
  });
  const { code } = (await mail.json()) as { code: string };
  expect(code).toMatch(/^[0-9]{6}$/);
  await page.getByLabel("Код из письма", { exact: true }).fill(code);
  await page
    .getByRole("button", { name: "Подтвердить код", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Профиль", exact: true })
    .first()
    .click();
  await page.getByLabel("Имя (необязательно)").fill("Синтетический профиль");
  await expect(page.getByRole("main").getByRole("link", { name: "Политика конфиденциальности" })).toHaveAttribute("href", "/ru/legal/privacy/");
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Изменения сохранены");
  await page.reload();
  await expect(page.getByLabel("Имя (необязательно)")).toHaveValue(
    "Синтетический профиль",
  );
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Пароль", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Мой дневник", exact: true }),
  ).toBeVisible();
  const appModule = /\/src\/main\.tsx(?:\?|$)/;
  const sessionEndpoint = "**/api/v1/session";
  let resumeApp = () => {};
  let resumeSession = () => {};
  const appGate = new Promise<void>(resolve => { resumeApp = resolve; });
  const sessionGate = new Promise<void>(resolve => { resumeSession = resolve; });
  await page.route(appModule, async route => { await appGate; await route.continue(); }, { times: 1 });
  await page.route(sessionEndpoint, async route => { await sessionGate; await route.continue(); }, { times: 1 });
  const guestHeading = page.getByRole("heading", { name: "ПикДневник - бесплатный дневник пикфлоуметрии" });
  try {
    const appRequested = page.waitForRequest(appModule);
    await page.reload({ waitUntil: "commit" });
    await appRequested;
    await expect(page.locator("#root")).toBeAttached();
    await expect.soft(guestHeading).toBeHidden({ timeout: 1000 });

    const sessionRequested = page.waitForRequest(sessionEndpoint);
    resumeApp();
    await sessionRequested;
    await expect(page.getByRole("status")).toHaveText("Загружаем…");
    await expect.soft(guestHeading).toBeHidden({ timeout: 1000 });
    await expect.soft(page).toHaveTitle("ПикДневник - дневник пикфлоуметрии", { timeout: 1000 });
  } finally {
    resumeApp();
    resumeSession();
  }
  await expect(page.getByRole("heading", { name: "Мой дневник", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Войти в дневник", exact: true })).toHaveCount(0);
  await expect(page.locator(".welcome-fallback")).toHaveCount(0);
  await expect(page).toHaveTitle("ПикДневник - дневник пикфлоуметрии");
  const expired = await request.post("/api/__synthetic__/expire", {
    headers: { Origin: new URL(page.url()).origin },
  });
  expect(expired.ok()).toBe(true);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Мой дневник", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Войти в дневник", exact: true }).click();
  await expect(page.getByLabel("Пароль", { exact: true })).toBeVisible();
  await expect(page).toHaveTitle("ПикДневник - вход в дневник пикфлоуметрии");
});

test("восстановление, смены пароля/почты и сохранение черновика после истечения входа", async ({
  page,
  request,
}) => {
  await page.route("**/*", async (route) => {
    if (new URL(route.request().url()).hostname === "127.0.0.1")
      await route.continue();
    else await route.abort();
  });
  const email = `security-${crypto.randomUUID()}@example.invalid`;
  const changedEmail = `changed-${crypto.randomUUID()}@example.invalid`;
  const password = "Original browser phrase 2026";
  async function mailbox(address: string) {
    const response = await request.post("/api/__synthetic__/mailbox", {
      data: { email: address },
      headers: { Origin: new URL(page.url()).origin },
    });
    const body = (await response.json()) as { code: string };
    expect(body.code).toMatch(/^[0-9]{6}$/);
    return body.code;
  }
  await page.goto("/");
  await expect(
    page.getByRole("button", { name: /^(Создать аккаунт|Create account)$/ }),
  ).toBeVisible();
  if (
    await page
      .getByRole("button", { name: "Create account", exact: true })
      .count()
  )
    await page.getByRole("button", { name: "RU / EN" }).click();
  await page
    .getByRole("button", { name: "Создать аккаунт", exact: true })
    .click();
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Пароль", { exact: true }).fill(password);
  await page.getByLabel("Повторите пароль", { exact: true }).fill(password);
  await page.getByRole("checkbox", { name: "Принимаю условия сервиса «ПикДневник»" }).check();
  await page.getByRole("checkbox", { name: "Даю согласие на обработку моих данных" }).check();
  await page
    .getByRole("button", { name: "Создать аккаунт", exact: true })
    .click();
  await expect(page.getByLabel("Код из письма")).toBeVisible();
  await page.getByLabel("Код из письма").fill(await mailbox(email));
  await page
    .getByRole("button", { name: "Подтвердить код", exact: true })
    .click();
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await page
    .getByRole("button", { name: "Не помню пароль", exact: true })
    .click();
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByRole("button", { name: "Получить код", exact: true }).click();
  await expect(page.getByLabel("Код из письма")).toBeVisible();
  await page.getByLabel("Код из письма").fill(await mailbox(email));
  await page
    .getByRole("button", { name: "Подтвердить код", exact: true })
    .click();
  await page
    .getByLabel("Новый пароль", { exact: true })
    .fill("Recovered browser phrase 2026");
  await page
    .getByLabel("Повторите пароль", { exact: true })
    .fill("Recovered browser phrase 2026");
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await page
    .getByRole("button", { name: "Профиль", exact: true })
    .first()
    .click();
  await page
    .getByRole("button", { name: "Изменить пароль", exact: true })
    .click();
  await page
    .getByLabel("Текущий пароль", { exact: true })
    .fill("Recovered browser phrase 2026");
  await page
    .getByLabel("Новый пароль", { exact: true })
    .fill("Changed browser phrase 2026");
  await page
    .getByLabel("Повторите пароль", { exact: true })
    .fill("Changed browser phrase 2026");
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await page
    .getByRole("button", { name: "Изменить почту", exact: true })
    .click();
  await page.getByLabel("Новый email", { exact: true }).fill(changedEmail);
  await page
    .getByLabel("Текущий пароль", { exact: true })
    .fill("Changed browser phrase 2026");
  await page.getByRole("button", { name: "Получить код", exact: true }).click();
  await expect(
    page.getByLabel("Код на прежнюю почту", { exact: true }),
  ).toBeVisible();
  await page
    .getByLabel("Код на прежнюю почту", { exact: true })
    .fill(await mailbox(email));
  await page
    .getByRole("button", { name: "Подтвердить код", exact: true })
    .first()
    .click();
  await page
    .getByLabel("Код на новую почту", { exact: true })
    .fill(await mailbox(changedEmail));
  await page
    .getByRole("button", { name: "Подтвердить код", exact: true })
    .click();
  await expect(page.getByText(changedEmail, { exact: true })).toBeVisible();
  await page.getByLabel("Имя (необязательно)").fill("Черновик после истечения");
  await request.post("/api/__synthetic__/expire", {
    data: {},
    headers: { Origin: new URL(page.url()).origin },
  });
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  const reauth = page.getByRole("region", { name: "Войти", exact: true });
  await reauth.getByLabel("Email", { exact: true }).fill(changedEmail);
  await reauth
    .getByLabel("Пароль", { exact: true })
    .fill("Changed browser phrase 2026");
  await reauth.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(reauth).toHaveCount(0);
  await expect(page.getByLabel("Имя (необязательно)")).toHaveValue(
    "Черновик после истечения",
  );
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Изменения сохранены");
});

test('удаление аккаунта закрывает дневник и позволяет новую регистрацию', async ({page, request}) => {
  await page.goto('/');
  await expect(page.getByRole('button',{name:/^(Create account|Создать аккаунт)$/})).toBeVisible();
  if(await page.getByRole('button',{name:'Create account',exact:true}).count())await page.getByRole('button',{name:'RU / EN'}).click();
  const email=`deleted-${crypto.randomUUID()}@example.invalid`;
  const password='Deletion synthetic phrase 2026';
  await page.getByRole('button',{name:'Создать аккаунт',exact:true}).click();
  await page.getByLabel('Email',{exact:true}).fill(email);
  await page.getByLabel('Пароль',{exact:true}).fill(password);
  await page.getByLabel('Повторите пароль',{exact:true}).fill(password);
  await page.getByRole('checkbox',{name:'Принимаю условия сервиса «ПикДневник»'}).check();
  await page.getByRole('checkbox',{name:'Даю согласие на обработку моих данных'}).check();
  await page.getByRole('button',{name:'Создать аккаунт',exact:true}).click();
  await expect(page.getByLabel('Код из письма',{exact:true})).toBeVisible();
  const mail=await request.post('/api/__synthetic__/mailbox',{data:{email},headers:{Origin:new URL(page.url()).origin}});
  await page.getByLabel('Код из письма',{exact:true}).fill((await mail.json()).code);
  await page.getByRole('button',{name:'Подтвердить код',exact:true}).click();
  await page.getByRole('button',{name:'Профиль',exact:true}).first().click();
  await page.getByRole('button',{name:'Удалить аккаунт',exact:true}).click();
  await page.getByRole('checkbox').check();
  await page.getByLabel('Текущий пароль',{exact:true}).fill('Wrong synthetic phrase 2026');
  await page.getByRole('button',{name:'Удалить аккаунт',exact:true}).click();
  await expect(page.getByRole('alert')).toBeVisible();
  await expect(page.getByLabel('Текущий пароль',{exact:true})).toHaveValue('Wrong synthetic phrase 2026');
  await page.getByLabel('Текущий пароль',{exact:true}).fill(password);
  await page.route('**/api/v1/account', async route=>{
    if(route.request().method()==='DELETE'){await route.fetch();await route.abort();}
    else await route.continue();
  });
  await page.getByRole('button',{name:'Удалить аккаунт',exact:true}).click();
  await page.getByRole('button',{name:'Проверить результат',exact:true}).click();
  await expect(page.getByRole('button',{name:'Создать аккаунт',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Профиль',exact:true})).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole('button',{name:'Создать аккаунт',exact:true})).toBeVisible();
});
