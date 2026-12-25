import { expect, test, type Page, type APIRequestContext } from "@playwright/test";
import constraints from "../../src/api/constraints.json" with { type: "json" };
async function register(page: Page, request: APIRequestContext) {
  await page.route("**/*", async (route) => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await page.goto("/");
  await expect(page.getByRole("button", { name: /^(Создать аккаунт|Create account)$/ })).toBeVisible();
  if (await page.getByRole("button", { name: "Create account", exact: true }).count())
    await page.getByRole("button", { name: "RU / EN" }).click();
  await page.getByRole("button", { name: "Создать аккаунт", exact: true }).click();
  const email = `diary-${crypto.randomUUID()}@example.invalid`;
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Пароль", { exact: true }).fill("Diary synthetic phrase 2026");
  await page.getByLabel("Повторите пароль", { exact: true }).fill("Diary synthetic phrase 2026");
  await page.getByRole("checkbox", { name: "Принимаю условия сервиса «ПикДневник»" }).check();
  await page.getByRole("checkbox", { name: "Даю согласие на обработку моих данных" }).check();
  await page.getByRole("button", { name: "Создать аккаунт", exact: true }).click();
  await expect(page.getByLabel("Код из письма")).toBeVisible();
  const mail = await request.post("/api/__synthetic__/mailbox", { data: { email }, headers: { Origin: new URL(page.url()).origin } });
  const { code } = await mail.json() as {
    code: string;
  };
  await page.getByLabel("Код из письма").fill(code);
  await page.getByRole("button", { name: "Подтвердить код", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Мой дневник", exact: true })).toBeVisible();
  return email;
}
async function add(page: Page, date = "2026-10-29") {
  await page.getByRole("button", { name: "Добавить измерение", exact: true }).first().click();
  await page.getByLabel("ПСВ, л/мин", { exact: true }).fill("480");
  await page.getByLabel("Дата", { exact: true }).fill(date);
  await page.getByLabel("Период", { exact: true }).selectOption("am");
  await page.getByText("Добавить подробности", { exact: true }).last().click();
  await page.getByLabel("Кашель", { exact: true }).check();
  await page.getByLabel("Комментарий", { exact: true }).fill("Синтетическая запись 🌿\nВторая строка");
  await page.getByRole("button", { name: "Сохранить измерение", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
}
async function showRange(page: Page, start: string, end: string) {
  await page.getByRole("button", { name: "Свой период", exact: true }).click();
  await page.getByLabel("Начало периода", { exact: true }).fill(start);
  await page.getByLabel("Конец периода", { exact: true }).fill(end);
  await page.getByRole("button", { name: "Показать", exact: true }).click();
  await expect(page.locator(".diary")).toHaveAttribute("aria-busy", "false");
}
test("дневник: процент, ориентир и пояснения читаются в своём контексте", async ({ page, request }, testInfo) => {
  await page.setViewportSize(testInfo.project.name === "mobile-chromium" ? { width: 320, height: 844 } : { width: 1280, height: 900 });
  await register(page, request);
  const earlier = page.getByRole("button", { name: "← Раньше", exact: true });
  const later = page.getByRole("button", { name: "Позже →", exact: true });
  await expect(page.locator(".chart-legend")).toBeVisible();
  await expect(earlier).toBeDisabled();
  await expect(later).toBeDisabled();
  await expect(page.getByText(/Соседний период доступен|Более ранних измерений нет/)).toHaveCount(0);

  await page.locator(".diary-heading").getByRole("button", { name: "Профиль", exact: true }).click();
  await page.getByRole("button", { name: "Настроить ПСВ", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Режим сравнения").selectOption("predicted");
  await dialog.getByLabel("Дата рождения").fill("1985-01-01");
  await dialog.getByLabel("Пол для расчёта").selectOption("male");
  await dialog.getByLabel("Рост, см").fill("180");
  await dialog.getByRole("button", { name: "Проверить изменения" }).click();
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await page.getByRole("button", { name: "Вернуться в дневник" }).click();

  const today = page.locator(".today-slots").getByRole("article").filter({ hasText: "Утро" });
  await today.getByRole("button", { name: "Добавить измерение" }).click();
  await dialog.getByLabel("ПСВ, л/мин").fill("700");
  await dialog.getByRole("button", { name: "Сохранить измерение" }).click();
  await expect(dialog).toHaveCount(0);
  const history = page.locator(".history-day").getByRole("article").filter({ hasText: "Утро" });
  for (const entry of [today, history]) {
    await expect(entry.getByText(/^\d+% от расчётной ПСВ · Зелёная зона$/)).toBeVisible();
    const basis = entry.getByText(/^Расчётная ПСВ: ≈\d+ л\/мин$/);
    await expect(basis).toBeHidden();
    await entry.getByText("Подробности", { exact: true }).click();
    await expect(basis).toBeVisible();
    await entry.getByText("Подробности", { exact: true }).click();
  }
  await expect(earlier).toBeDisabled();
  await expect(earlier).toHaveAccessibleDescription("Более ранних измерений нет.");
  await expect(later).toBeDisabled();
  await expect(page.getByText(/Соседний период доступен/)).toHaveCount(0);
  const zoneHelp = page.getByText(/Цвет не отражает симптомы/);
  await expect(zoneHelp).toHaveCount(1);
  await expect(page.locator(".chart-legend + p")).toHaveText(/Цвет не отражает симптомы/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);
  await today.screenshot({ path: testInfo.outputPath("today-ru.png") });
  await history.screenshot({ path: testInfo.outputPath("history-ru.png") });
  await zoneHelp.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath("legend-ru.png") });

  const mark = page.locator(".chart-point[role=button]").first();
  await mark.focus();
  await page.keyboard.press("Enter");
  const point = page.getByRole("region", { name: "Подробности точки" });
  await expect(point.getByText(/^\d+% от расчётной ПСВ · Зелёная зона$/)).toBeVisible();
  await expect(point.getByText(/^Расчётная ПСВ: ≈\d+ л\/мин$/)).toBeVisible();
  await point.getByRole("button", { name: "Закрыть подробности" }).click();

  await page.getByRole("button", { name: "RU / EN", exact: true }).click();
  const englishToday = page.locator(".today-slots").getByRole("article").filter({ hasText: "Morning" });
  await expect(englishToday.getByText(/^\d+% of predicted PEF · Green zone$/)).toBeVisible();
  await englishToday.getByText("Details", { exact: true }).click();
  await expect(englishToday.getByText(/^Predicted PEF: ≈\d+ L\/min$/)).toBeVisible();
  await expect(page.locator(".chart-legend + p")).toHaveText(/Colour does not reflect symptoms/);
  await englishToday.screenshot({ path: testInfo.outputPath("today-en.png") });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);

  await page.getByRole("button", { name: "RU / EN", exact: true }).click();
  await showRange(page, "2020-01-01", "2025-01-01");
  await expect(page.locator(".range-form").getByRole("alert")).toHaveText("Выберите период не длиннее 5 календарных лет.");
  await expect(history.getByText(/от расчётной ПСВ/)).toBeVisible();
});
test("профиль: кнопка возврата сохраняет период и фокус", async ({ page, request }) => {
  await register(page, request);
  await page.getByRole("button", { name: "Свой период", exact: true }).click();
  await page.getByLabel("Начало периода", { exact: true }).fill("2026-10-01");
  await page.getByLabel("Конец периода", { exact: true }).fill("2026-10-31");
  await page.getByRole("button", { name: "Показать", exact: true }).click();
  await expect(page.locator(".diary")).toHaveAttribute("aria-busy", "false");
  const profile = page.locator(".diary-heading").getByRole("button", { name: "Профиль", exact: true });
  await profile.click();
  await expect(page.getByRole("button", { name: "Вернуться в дневник", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "RU / EN", exact: true }).click();
  await page.getByRole("button", { name: "Return to diary", exact: true }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByLabel("Period start", { exact: true })).toHaveValue("2026-10-01");
  await expect(page.getByLabel("Period end", { exact: true })).toHaveValue("2026-10-31");
  await expect(page.locator(".diary-heading").getByRole("button", { name: "Profile", exact: true })).toBeFocused();
});
test("дневник: создание, параметры, правка, удаление и RAM-отмена", async ({ page, request }) => {
  await register(page, request);
  await add(page);
  await showRange(page, "2026-10-23", "2026-10-29");
  await page.reload();
  await showRange(page, "2026-10-23", "2026-10-29");
  await expect(page.getByText("480", { exact: false }).first()).toBeVisible();
  await page.locator(".diary-heading").getByRole("button", { name: "Профиль", exact: true }).click();
  await page.getByRole("button", { name: "Настроить ПСВ", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Режим сравнения", { exact: true }).selectOption("personal");
  await dialog.getByLabel("Лучшая личная ПСВ, л/мин", { exact: true }).fill("600");
  await dialog.getByRole("button", { name: "Проверить изменения", exact: true }).click();
  await expect(dialog.getByText("Лучшая личная ПСВ: 600 л/мин")).toBeVisible();
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("button", { name: "Дневник", exact: true }).click();
  await expect(page.locator(".history-day").getByText("80% от лучшей личной ПСВ · Зелёная зона", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Редактировать", exact: true }).first().click();
  await page.getByLabel("ПСВ, л/мин", { exact: true }).fill("500");
  await page.getByRole("button", { name: "Сохранить измерение", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("button", { name: "Удалить", exact: true }).first().click();
  await page.getByRole("button", { name: "Отменить удаление", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText(/500/).first()).toBeVisible();
  await page.reload();
  await showRange(page, "2026-10-23", "2026-10-29");
  await expect(page.getByText(/500/).first()).toBeVisible();
  await page.getByRole("button", { name: "RU / EN" }).click();
  await expect(page.getByRole("heading", { name: "My diary", exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
test("дневник: конфликт вкладок, потерянный ответ и повторный вход с черновиком", async ({ page, request, context }) => {
  const email = await register(page, request);
  await add(page);
  await showRange(page, "2026-10-23", "2026-10-29");
  const second = await context.newPage();
  await second.goto("/");
  await showRange(second, "2026-10-23", "2026-10-29");
  await page.getByRole("button", { name: "Редактировать", exact: true }).first().click();
  await second.getByRole("button", { name: "Редактировать", exact: true }).first().click();
  await page.getByLabel("ПСВ, л/мин", { exact: true }).fill("500");
  await page.getByRole("button", { name: "Сохранить измерение", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await second.getByLabel("ПСВ, л/мин", { exact: true }).fill("520");
  await second.getByRole("button", { name: "Сохранить измерение", exact: true }).click();
  await expect(second.getByText("Ваши изменения", { exact: true })).toBeVisible();
  await expect(second.getByText("Сохранено сейчас", { exact: true })).toBeVisible();
  await second.getByRole("button", { name: "Продолжить со своими данными", exact: true }).click();
  let writes = 0;
  await second.route("**/api/v1/measurements/*", async (route) => {
    if (route.request().method() === "PUT") {
      writes++;
      await route.fetch();
      await route.abort();
    }
    else
      await route.continue();
  });
  await second.getByRole("button", { name: "Сохранить измерение", exact: true }).click();
  await second.getByRole("dialog").getByRole("button", { name: "Проверить результат", exact: true }).click();
  await expect(second.getByRole("dialog")).toHaveCount(0);
  expect(writes).toBe(1);
  await second.unroute("**/api/v1/measurements/*");
  await second.getByRole("button", { name: "Редактировать", exact: true }).first().click();
  await second.getByLabel("Комментарий", { exact: true }).fill("Черновик после истечения");
  await request.post("/api/__synthetic__/expire", { headers: { Origin: new URL(page.url()).origin } });
  await second.getByRole("button", { name: "Сохранить измерение", exact: true }).click();
  await expect(second.getByText("Вход истёк. Войдите снова; ввод в открытой форме сохранён.")).toBeVisible();
  await second.getByLabel("Email", { exact: true }).fill(email);
  await second.getByLabel("Пароль", { exact: true }).fill("Diary synthetic phrase 2026");
  await second.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(second.getByLabel("Комментарий", { exact: true })).toHaveValue("Черновик после истечения");
  await second.getByRole("button", { name: "Сохранить измерение", exact: true }).click();
  await expect(second.getByRole("dialog")).toHaveCount(0);
  await second.close();
});

test("дневник: смена аккаунта в соседней вкладке блокирует сохранение черновика", async ({ page, request, context }) => {
  const email = await register(page, request);
  const firstSession = await page.request.get("/api/v1/session");
  const { profile: firstProfile } = await firstSession.json() as { profile: { id: string } };
  const addToday = (tab: Page) => tab.locator(".today-slots").getByRole("button", {
    name: "Добавить измерение", exact: true,
  });
  await addToday(page).first().click();
  const draft = page.getByRole("dialog");
  await draft.getByLabel("ПСВ, л/мин").fill("523");

  // Фоновая проверка может ещё не увидеть смену сессии, пока форма остаётся открытой.
  await page.route("**/api/v1/session", route => route.abort());
  const second = await context.newPage();
  await second.goto("/");
  await second.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(second.getByRole("button", { name: "Выйти", exact: true })).toHaveCount(0);
  await register(second, request);
  const secondSession = await second.request.get("/api/v1/session");
  const { profile: secondProfile } = await secondSession.json() as { profile: { id: string } };
  expect(secondProfile.id).not.toBe(firstProfile.id);

  let writes = 0;
  await page.route("**/api/v1/measurements", async route => {
    writes++;
    await route.abort();
  });
  const permit = page.waitForResponse(response => response.url().endsWith("/operations/permits") &&
    response.request().postDataJSON()?.kind === "measurement_create");
  await draft.getByRole("button", { name: "Сохранить измерение", exact: true }).click();
  const rejected = await permit;
  expect(rejected.request().postDataJSON().expected_account_id).toBe(firstProfile.id);
  expect(rejected.status()).toBe(409);
  expect(await rejected.json()).toHaveProperty("code", "account_context_changed");
  await expect(draft.getByRole("alert")).toContainText("В этой вкладке открыт другой аккаунт");
  await expect(draft.getByLabel("ПСВ, л/мин")).toHaveValue("523");
  expect(writes).toBe(0);

  await second.reload();
  await expect(addToday(second)).toHaveCount(2);
  await second.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(second.getByRole("button", { name: "Выйти", exact: true })).toHaveCount(0);
  await second.goto("/?action=login");
  await second.getByLabel("Email", { exact: true }).fill(email);
  await second.getByLabel("Пароль", { exact: true }).fill("Diary synthetic phrase 2026");
  await second.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(addToday(second)).toHaveCount(2);
});

test("отмена: пауза таймера и занятый слот сохраняют восстановление", async ({ page, request, context }, testInfo) => {
  await register(page, request);
  // Both dates used by undo must stay in view when the current week moves.
  await page.getByRole("button", { name: "Свой период", exact: true }).click();
  await page.getByLabel("Начало периода", { exact: true }).fill("2026-10-28");
  await page.getByLabel("Конец периода", { exact: true }).fill("2026-10-29");
  await page.getByRole("button", { name: "Показать", exact: true }).click();
  await expect(page.locator(".diary")).toHaveAttribute("aria-busy", "false");
  await add(page);
  await page.getByRole("button", { name: "Удалить", exact: true }).first().click();
  const undo = page.getByRole("button", { name: "Отменить удаление", exact: true });
  await undo.hover();
  await undo.focus();
  const dimensions=await page.locator('.undo').boundingBox();
  const previousColours=await page.addStyleTag({content:'.undo{background:#edf5ee;color:#263b3a;border-color:#8aae9a}.undo small{color:#607069}.undo button{background:white;border-color:#b8cbc6;color:#244e48}'});
  expect(await page.locator('.undo').boundingBox()).toEqual(dimensions);
  await previousColours.evaluate(el=>el.parentNode?.removeChild(el));
  await page.screenshot({path:testInfo.outputPath('undo-ru.png')});
  await page.getByRole('button',{name:'RU / EN',exact:true}).click();
  await page.locator('.undo').scrollIntoViewIfNeeded();
  await page.screenshot({path:testInfo.outputPath('undo-en.png')});
  await page.getByRole('button',{name:'RU / EN',exact:true}).click();
  await undo.focus();
  await page.clock.install();
  await page.clock.fastForward(11000);
  await expect(undo).toBeVisible();
  const second = await context.newPage();
  await second.goto("/");
  await add(second);
  await undo.click();
  await expect(page.getByRole("dialog").getByText("Это место уже занято", { exact: true })).toBeVisible();
  await expect(page.getByRole("dialog").locator(".measurement-summary").getByText("29.10.2026", { exact: true })).toHaveCount(2);
  await page.getByRole("button", { name: "Вернуться к форме", exact: true }).click();
  await expect(page.getByLabel("Комментарий", { exact: true })).toHaveValue("Синтетическая запись 🌿\nВторая строка");
  await page.getByLabel("Дата", { exact: true }).fill("2026-10-28");
  await page.getByRole("button", { name: "Сохранить измерение", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator(".history-day")).toHaveCount(2);
  await second.close();
});

test("история: 14 полных дат, подгрузка и сохранение глубины после правки",async({page,request})=>{
  test.setTimeout(60000);
  await register(page,request);
  for(let day=1;day<=15;day++) {
    await page.getByRole("button",{name:"Добавить измерение",exact:true}).first().click();
    await page.getByLabel("ПСВ, л/мин",{exact:true}).fill(String(400+day));
    await page.getByLabel("Дата",{exact:true}).fill(`2026-10-${String(day).padStart(2,"0")}`);
    await page.getByRole("button",{name:"Сохранить измерение",exact:true}).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
  }
  if(!await page.getByLabel('Начало периода',{exact:true}).count()) await page.getByRole('button',{name:'Свой период',exact:true}).click();
  await page.getByLabel("Начало периода",{exact:true}).fill("2026-10-01");
  await page.getByLabel("Конец периода",{exact:true}).fill("2026-10-31");
  await page.getByRole("button",{name:"Показать",exact:true}).click();
  await expect(page.locator(".history-day")).toHaveCount(14);
  await page.getByRole("button",{name:"Показать ещё",exact:true}).click();
  await expect(page.locator(".history-day")).toHaveCount(15);
  await page.locator('.diary-heading').getByRole('button',{name:'Профиль',exact:true}).click();
  await page.getByRole('button',{name:'Настроить ПСВ',exact:true}).click();
  await page.getByLabel('Режим сравнения',{exact:true}).selectOption('personal');
  await page.getByLabel('Лучшая личная ПСВ, л/мин',{exact:true}).fill('600');
  await page.getByRole('button',{name:'Проверить изменения',exact:true}).click();
  await page.getByRole('dialog').getByRole('button',{name:'Сохранить',exact:true}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.getByRole('button',{name:'Дневник',exact:true}).click();
  await expect(page.locator('.diary')).toHaveAttribute('aria-busy','false');
  await expect(page.locator('.history-day')).toHaveCount(15);
  await expect(page.getByLabel('Начало периода',{exact:true})).toHaveValue('2026-10-01');
  await expect(page.locator(".history-day .zone-yellow")).toHaveCount(15);
  await page.getByRole('button',{name:'По месяцам',exact:true}).click();
  await expect(page.locator('.chart-kind')).toHaveText('По месяцам');
  await page.locator('.monthly-summary button').first().click();
  await expect(page.locator('.chart-kind')).toHaveText('По дням');
  await page.getByRole('button',{name:'Редактировать',exact:true}).last().click();
  await page.getByLabel('ПСВ, л/мин',{exact:true}).fill('480');
  await page.getByRole('button',{name:'Сохранить измерение',exact:true}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.getByRole('button',{name:'Назад к обзору',exact:true}).click();
  await expect(page.locator('.history-day')).toHaveCount(15);
  await expect(page.locator('.history-day').filter({has:page.getByRole('heading',{name:'2 окт. 2026 г.',exact:true})})).toContainText('480');
  await expect(page.locator('.monthly-summary button').first()).toBeFocused();
  await page.getByRole("button",{name:"Редактировать",exact:true}).last().click();
  await page.getByLabel("ПСВ, л/мин",{exact:true}).fill("490");
  await page.getByRole("button",{name:"Сохранить измерение",exact:true}).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator(".history-day")).toHaveCount(15);
  await expect(page.locator(".history-day").last()).toContainText("490");
  let release: () => void = () => {};
  let seen: () => void = () => {};
  const delayed = new Promise<void>(resolve => {release=resolve;});
  const intercepted = new Promise<void>(resolve => {seen=resolve;});
  await page.route("**/api/v1/diary/overview",async route=>{
    if(route.request().postDataJSON().start === "2026-10-01") {
      const response=await route.fetch(); seen(); await delayed; await route.fulfill({response});
    } else await route.continue();
  });
  await page.getByRole("button",{name:"Обновить данные",exact:true}).click();
  await intercepted;
  if(!await page.getByLabel('Начало периода',{exact:true}).count()) await page.getByRole('button',{name:'Свой период',exact:true}).click();
  await page.getByLabel("Начало периода",{exact:true}).fill("2026-10-15");
  await page.getByLabel("Конец периода",{exact:true}).fill("2026-10-15");
  await page.getByRole("button",{name:"Показать",exact:true}).click();
  await expect(page.locator(".history-day")).toHaveCount(1);
  const oldHistory=page.waitForResponse(response=>response.url().endsWith("/diary/history"));
  release(); await oldHistory;
  await expect(page.locator(".diary")).toHaveAttribute("aria-busy","false");
  await expect(page.locator(".history-day")).toHaveCount(1);

});

test("ошибка первой загрузки сегодня допускает явный повтор",async({page,request})=>{
  await register(page,request);
  let failures=0;
  await page.route("**/api/v1/diary/today",async route=>{
    failures++;
    if(failures===1) await route.fulfill({status:503,contentType:"application/problem+json",body:JSON.stringify({code:"storage_unavailable"})});
    else await route.continue();
  });
  await page.reload();
  await page.getByRole("button",{name:"Повторить загрузку",exact:true}).click();
  await expect(page.getByRole("heading",{name:/Сегодня ·/})).toBeVisible();
  expect(failures).toBe(2);
});

test('первый обзор выбирает неделю или две, обновление сохраняет ручной период',async({page,request})=>{
  const firstToday=page.waitForResponse(response=>response.url().endsWith('/api/v1/diary/today')&&response.ok());
  await register(page,request);
  const {local:{today}}=await (await firstToday).json() as {local:{today:string}};
  const dateAt=(offset:number)=>{
    const date=new Date(`${today}T12:00:00Z`);
    date.setUTCDate(date.getUTCDate()+offset);
    return date.toISOString().slice(0,10);
  };
  const picker=page.locator('.period-segments');
  const week=picker.getByRole('button',{name:'Неделя',exact:true});
  const twoWeeks=picker.getByRole('button',{name:'Две недели',exact:true});
  const month=picker.getByRole('button',{name:'Месяц',exact:true});
  await expect(page.locator('.chart-section')).toBeVisible();
  await expect(week).toHaveAttribute('aria-pressed','true');
  await add(page,dateAt(-6));
  await add(page,dateAt(-14));
  await page.reload();
  await expect(page.locator('.chart-section')).toBeVisible();
  await expect(week).toHaveAttribute('aria-pressed','true');

  await add(page,dateAt(-13));
  await page.reload();
  await expect(twoWeeks).toHaveAttribute('aria-pressed','true');
  await expect(page.locator('.history-day')).toHaveCount(2);
  await month.click();
  await expect(month).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:'Обновить данные',exact:true}).click();
  await expect(page.getByText('Данные обновлены',{exact:true})).toBeVisible();
  await expect(month).toHaveAttribute('aria-pressed','true');
  await page.route('**/api/v1/diary/overview',route=>route.fulfill({
    status:503,contentType:'application/problem+json',body:JSON.stringify({code:'storage_unavailable'}),
  }),{times:1});
  await page.reload();
  await page.getByRole('button',{name:'Повторить загрузку',exact:true}).click();
  await expect(twoWeeks).toHaveAttribute('aria-pressed','true');
});

test('график: 7/8/14/15/90/91, сохранённый ручной вид и переход из короткого месяца',async({page,request})=>{
  await register(page,request);
  await add(page);
  const show=async(start:string,end:string)=>{
    if(!await page.getByLabel('Начало периода',{exact:true}).count()) await page.getByRole('button',{name:'Свой период',exact:true}).click();
    await page.getByLabel('Начало периода',{exact:true}).fill(start);
    await page.getByLabel('Конец периода',{exact:true}).fill(end);
    await page.getByRole('button',{name:'Показать',exact:true}).click();
    await expect(page.locator('.diary')).toHaveAttribute('aria-busy','false');
    await expect(page.locator('.chart-section')).toBeVisible();
  };
  await expect(page.getByRole('group',{name:'Данные графика'})).toBeVisible();
  await show('2026-10-22','2026-10-29');
  await expect(page.locator('.chart-kind')).toHaveText('Утро и вечер');
  await show('2026-10-16','2026-10-29');
  await expect(page.locator('.chart-kind')).toHaveText('Утро и вечер');
  await show('2026-10-15','2026-10-29');
  await expect(page.locator('.chart-kind')).toHaveText('По дням');
  await expect(page.getByRole('button',{name:'По месяцам',exact:true})).toHaveCount(0);
  await show('2026-09-29','2026-10-29');
  await page.getByRole('button',{name:'По месяцам',exact:true}).click();
  await expect(page.locator('.chart-kind')).toHaveText('По месяцам');
  await page.getByRole('button',{name:'Авто',exact:true}).click();
  await show('2026-10-23','2026-10-29');
  await expect(page.locator('.chart-kind')).toHaveText('Утро и вечер');
  await show('2026-07-29','2026-10-29');
  await expect(page.locator('.chart-kind')).toHaveText('По месяцам');
  await page.getByRole('button',{name:'Авто',exact:true}).click();
  await show('2026-08-01','2026-10-29'); // 90 дней
  await expect(page.locator('.chart-kind')).toHaveText('По дням');
  await show('2026-07-31','2026-10-29'); // 91 день, июль — один день
  await expect(page.locator('.chart-kind')).toHaveText('По месяцам');
  await page.getByRole('button',{name:/Открыть дни: 31 июля/}).click();
  await expect(page.locator('.chart-kind')).toHaveText('Утро и вечер');
  await expect(page.getByLabel('Начало периода',{exact:true})).toHaveValue('2026-07-31');
  await expect(page.getByLabel('Конец периода',{exact:true})).toHaveValue('2026-07-31');
  await page.getByRole('button',{name:'Назад к обзору',exact:true}).click();
  await expect(page.locator('.chart-kind')).toHaveText('По месяцам');
  await expect(page.getByLabel('Начало периода',{exact:true})).toHaveValue('2026-07-31');
  await expect(page.getByLabel('Конец периода',{exact:true})).toHaveValue('2026-10-29');
  await page.getByRole('button',{name:'По дням',exact:true}).click();
  await page.reload();
  await page.getByRole('button',{name:'Месяц',exact:true}).click();
  await expect(page.getByRole('button',{name:'По дням',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(page.locator('.chart-kind')).toHaveText('По дням');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});

test('точка: клавиатура, полный комментарий, правка и RU/EN без потери ввода',async({page,request})=>{
  await register(page,request);
  await add(page);
  await showRange(page, '2026-10-23', '2026-10-29');
  const mark=page.locator('.chart-point[role=button]').first();
  await mark.focus();
  await page.keyboard.press('Enter');
  const details=page.getByRole('region',{name:'Подробности точки'});
  await expect(details.getByText('Синтетическая запись 🌿\nВторая строка')).toBeAttached();
  await details.getByRole('button',{name:'Редактировать',exact:true}).click();
  await page.getByLabel('Комментарий',{exact:true}).fill('Черновик графика');
  await page.getByRole('dialog').getByRole('button',{name:'RU / EN',exact:true}).click();
  await expect(page.getByLabel('Comment',{exact:true})).toHaveValue('Черновик графика');
  await page.getByRole('button',{name:'Save measurement',exact:true}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByText('Measurement saved',{exact:true})).toBeVisible();
});

test('ручная проверка: соседние недели, столбики, refresh и геометрия RU/EN',async({page,request,context},testInfo)=>{
  await page.setViewportSize(testInfo.project.name==='mobile-chromium'?{width:390,height:844}:{width:1280,height:900});
  await register(page,request);
  await add(page);
  await page.getByRole('button',{name:'Добавить измерение',exact:true}).first().click();
  await page.getByLabel('Дата',{exact:true}).fill('2026-10-16');
  await page.getByLabel('ПСВ, л/мин',{exact:true}).fill('480');
  await page.getByRole('button',{name:'Сохранить измерение',exact:true}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  if(!await page.getByLabel('Начало периода',{exact:true}).count()) await page.getByRole('button',{name:'Свой период',exact:true}).click();
  await page.getByLabel('Начало периода',{exact:true}).fill('2026-10-23');
  await page.getByLabel('Конец периода',{exact:true}).fill('2026-10-29');
  await page.getByRole('button',{name:'Показать',exact:true}).click();
  await expect(page.locator('.chart-kind')).toHaveText('Утро и вечер');
  await expect(page.locator('.diary')).toHaveAttribute('aria-busy','false');
  const count=await page.locator('.diary-statistics').textContent();
  await page.getByRole('button',{name:'Столбчатая',exact:true}).click();
  await expect(page.locator('[data-sample-bar]')).toHaveCount(1);
  await expect(page.locator('.diary-statistics')).toHaveText(count!);
  await page.getByRole('button',{name:'← Раньше',exact:true}).click();
  await expect(page.getByLabel('Начало периода',{exact:true})).toHaveValue('2026-10-16');
  await expect(page.getByLabel('Конец периода',{exact:true})).toHaveValue('2026-10-22');
  await expect(page.locator('.history-day')).toHaveCount(1);
  const second=await context.newPage();
  await second.goto('/');
  await showRange(second, '2026-10-23', '2026-10-29');
  await second.getByRole('button',{name:'Редактировать',exact:true}).first().click();
  await second.getByLabel('Комментарий',{exact:true}).fill('Внешняя правка навигации');
  await second.getByRole('button',{name:'Сохранить измерение',exact:true}).click();
  await expect(second.getByRole('dialog')).toHaveCount(0);
  await page.getByRole('button',{name:'Позже →',exact:true}).click();
  await expect(page.getByLabel('Начало периода',{exact:true})).toHaveValue('2026-10-23');
  await expect(page.locator('.history-day')).toHaveCount(1);
  await expect(page.locator('.history-day .comment')).toHaveText('Внешняя правка навигации');
  await second.getByRole('button',{name:'Редактировать',exact:true}).first().click();
  await second.getByLabel('Комментарий',{exact:true}).fill('Внешняя правка обновления');
  await second.getByRole('button',{name:'Сохранить измерение',exact:true}).click();
  await expect(second.getByRole('dialog')).toHaveCount(0);
  await second.close();
  await page.getByRole('button',{name:'Обновить данные',exact:true}).click();
  await expect(page.getByText('Данные обновлены',{exact:true})).toBeVisible();
  await expect(page.locator('.history-day .comment')).toHaveText('Внешняя правка обновления');
  await page.route('**/api/v1/diary/overview',route=>route.fulfill({status:503,contentType:'application/problem+json',body:JSON.stringify({code:'storage_unavailable'})}));
  await page.getByRole('button',{name:'Обновить данные',exact:true}).click();
  await expect(page.locator('.diary > .error')).toBeVisible();
  await expect(page.locator('.history-day')).toHaveCount(1);
  await page.unroute('**/api/v1/diary/overview');
  await page.getByRole('button',{name:'Обновить данные',exact:true}).click();
  await expect(page.getByText('Данные обновлены',{exact:true})).toBeVisible();
  const geometry=await page.locator('.range-form').evaluate(el=>({inputs:[...el.querySelectorAll('input')].map(x=>x.getBoundingClientRect().bottom),button:el.querySelector('button')!.getBoundingClientRect().bottom}));
  if(testInfo.project.name==='desktop-chromium') expect(Math.abs(geometry.inputs[0]!-geometry.button)).toBeLessThan(1);
  await page.locator('.range-form').scrollIntoViewIfNeeded();
  await page.screenshot({path:testInfo.outputPath('period-controls-ru.png')});
  await page.locator('.chart-section').scrollIntoViewIfNeeded();
  await page.screenshot({path:testInfo.outputPath('weekly-bars-ru.png')});
  await page.getByRole('button',{name:'RU / EN',exact:true}).click();
  await expect(page.getByRole('button',{name:'Bar',exact:true})).toHaveAttribute('aria-pressed','true');
  await page.locator('.chart-section').scrollIntoViewIfNeeded();
  await page.screenshot({path:testInfo.outputPath('weekly-bars-en.png')});
  await page.getByRole('button',{name:'Line',exact:true}).click();
  await page.locator('.diary-heading').getByRole('button',{name:'Profile',exact:true}).click();
  await expect(page.getByText('Security',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Change password',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Change email',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Set up PEF',exact:true}).click();
  const dialog=page.getByRole('dialog');
  await dialog.getByLabel('Comparison mode',{exact:true}).selectOption('personal');
  await dialog.getByLabel('Personal best PEF, L/min',{exact:true}).fill('600');
  await dialog.evaluate(el=>el.scrollTo({top:0}));
  await page.screenshot({path:testInfo.outputPath('pef-editor-en.png')});
  await dialog.getByRole('button',{name:'RU / EN',exact:true}).click();
  await page.screenshot({path:testInfo.outputPath('pef-editor-ru.png')});
  await dialog.getByRole('button',{name:'RU / EN',exact:true}).click();
  await dialog.getByRole('button',{name:'Review changes',exact:true}).click();
  await dialog.getByRole('button',{name:'Save',exact:true}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Set up PEF',exact:true})).toBeFocused();
  await page.screenshot({path:testInfo.outputPath('profile-en.png')});
  await page.getByRole('button',{name:'Return to diary',exact:true}).click();
  await expect(page.getByLabel('Period start',{exact:true})).toHaveValue('2026-10-23');
  await expect(page.locator('[data-zone-band]')).toHaveCount(1);
  await expect(page.getByText(/80%/).first()).toBeVisible();
  await expect(page.locator('.diary-heading').getByRole('button',{name:'Profile',exact:true})).toBeFocused();
  await page.locator('.chart-section').scrollIntoViewIfNeeded();
  await page.screenshot({path:testInfo.outputPath('zone-background-en.png')});
  await page.getByRole('button',{name:'RU / EN',exact:true}).click();
  await page.locator('.chart-section').scrollIntoViewIfNeeded();
  await page.screenshot({path:testInfo.outputPath('zone-background-ru.png')});
  if(testInfo.project.name==='desktop-chromium'){
    await page.setViewportSize({width:768,height:900});
    await page.locator('.range-form').scrollIntoViewIfNeeded();
    await page.screenshot({path:testInfo.outputPath('period-controls-768.png')});
  }
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.locator('.diary-heading').getByRole('button',{name:'Профиль',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Профиль',exact:true})).toBeVisible();
  await expect(page).toHaveURL(/\/account$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('heading',{name:'Мой дневник',exact:true})).toBeVisible();
  await expect(page.getByLabel('Начало периода',{exact:true})).toHaveValue('2026-10-23');
});

test('профиль: конфликт ПСВ, reauth с черновиком, unknown-result и очистка аккаунта',async({page,request,context})=>{
  const email=await register(page,request);
  await page.locator('.diary-heading').getByRole('button',{name:'Профиль',exact:true}).click();
  await page.getByRole('button',{name:'Настроить ПСВ',exact:true}).click();
  const dialog=page.getByRole('dialog');
  await dialog.getByLabel('Режим сравнения',{exact:true}).selectOption('personal');
  await dialog.getByLabel('Лучшая личная ПСВ, л/мин',{exact:true}).fill('600');
  const second=await context.newPage();
  await second.goto('/account');
  await second.getByRole('button',{name:'Настроить ПСВ',exact:true}).click();
  await second.getByLabel('Режим сравнения',{exact:true}).selectOption('personal');
  await second.getByLabel('Лучшая личная ПСВ, л/мин',{exact:true}).fill('650');
  await dialog.getByRole('button',{name:'Проверить изменения',exact:true}).click();
  await dialog.getByRole('button',{name:'Сохранить',exact:true}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await second.getByRole('button',{name:'Проверить изменения',exact:true}).click();
  await expect(second.getByText(/Параметры изменились в другом окне/)).toBeVisible();
  await second.getByRole('button',{name:'Продолжить со своими данными',exact:true}).click();
  await request.post('/api/__synthetic__/expire',{headers:{Origin:new URL(page.url()).origin}});
  await second.getByRole('button',{name:'Проверить изменения',exact:true}).click();
  await expect(second.getByText(/Вход истёк. Войдите снова;/)).toBeVisible();
  await second.getByLabel('Email',{exact:true}).fill(email);
  await second.getByLabel('Пароль',{exact:true}).fill('Diary synthetic phrase 2026');
  await second.getByRole('button',{name:'Войти',exact:true}).click();
  await expect(second.getByLabel('Лучшая личная ПСВ, л/мин',{exact:true})).toHaveValue('650');
  await second.getByRole('dialog').getByRole('button',{name:'RU / EN',exact:true}).click();
  await expect(second.getByLabel('Personal best PEF, L/min',{exact:true})).toHaveValue('650');
  await second.getByRole('button',{name:'Review changes',exact:true}).click();
  let writes=0;
  await second.route('**/api/v1/comparison',async route=>{
    if(route.request().method()==='PUT'){writes++;await route.fetch();await route.abort();}else await route.continue();
  });
  await second.getByRole('dialog').getByRole('button',{name:'Save',exact:true}).click();
  await second.getByRole('dialog').getByRole('button',{name:'Check result',exact:true}).click();
  await expect(second.getByRole('dialog')).toHaveCount(0);
  expect(writes).toBe(1);
  await second.unroute('**/api/v1/comparison');
  await second.getByRole('button',{name:'Set up PEF',exact:true}).click();
  await expect(second.getByLabel('Personal best PEF, L/min',{exact:true})).toHaveValue('650');
  second.once('dialog',d=>d.accept());
  await second.getByRole('button',{name:'Close',exact:true}).click();
  await second.getByRole('button',{name:'Sign out',exact:true}).click();
  await expect(second.getByRole('heading',{name:'My diary',exact:true})).toHaveCount(0);
  expect(await second.locator('input[value="650"]').count()).toBe(0);
  await second.close();
});

test('компактные периоды: временные месяцы, явный выбор, черновик и preset',async({page,request})=>{
  await register(page,request);
  await expect(page.getByRole('button',{name:'← Раньше',exact:true})).toBeDisabled();
  await add(page,"2026-10-01");
  await expect(page.getByLabel('Начало периода',{exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Утро и вечер',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Год',exact:true}).click();
  await page.getByRole('button',{name:'По месяцам',exact:true}).click();
  await page.getByRole('button',{name:'Неделя',exact:true}).click();
  await expect(page.getByRole('button',{name:'По месяцам',exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'По дням',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(page.locator('.chart-kind')).toHaveText('Утро и вечер');
  await page.getByRole('button',{name:'Год',exact:true}).click();
  await expect(page.locator('.chart-kind')).toHaveText('По месяцам');
  await page.getByRole('button',{name:'Неделя',exact:true}).click();
  await page.getByRole('button',{name:'По дням',exact:true}).click(); // Уже активный временный выбор должен сохраниться.
  await page.getByRole('button',{name:'Год',exact:true}).click();
  await expect(page.locator('.chart-kind')).toHaveText('По дням');
  await page.getByRole('button',{name:'Неделя',exact:true}).click();
  await expect(page.getByRole('button',{name:'Неделя',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(page.locator('.diary')).toHaveAttribute('aria-busy','false');
  const current=await page.locator('.period-navigation p').textContent();
  await page.getByRole('button',{name:'← Раньше',exact:true}).click();
  await expect(page.getByRole('button',{name:'Неделя',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(page.getByLabel('Начало периода',{exact:true})).toHaveCount(0);
  await expect(page.locator('.period-navigation p')).not.toHaveText(current!);
  await page.getByRole('button',{name:'Неделя',exact:true}).click();
  await expect(page.locator('.period-navigation p')).toHaveText(current!);
  await page.getByRole('button',{name:'Свой период',exact:true}).click();
  await page.getByLabel('Начало периода',{exact:true}).fill('2026-01-01');
  await expect(page.locator('.period-navigation p')).toHaveText(current!);
  await page.getByRole('button',{name:'Показать',exact:true}).click();
  await expect(page.locator('.period-navigation p')).toContainText('1 янв. 2026');
  await page.reload();
  await expect(page.getByRole('button',{name:'По дням',exact:true})).toHaveAttribute('aria-pressed','true');
});

test('ошибки чтения сохраняют показанный период, активный выбор и ручные даты',async({page,request})=>{
  await register(page,request);
  await expect(page.locator('.chart-section')).toBeVisible();
  const dates=await page.locator('.period-navigation p').textContent();
  await page.route('**/api/v1/diary/overview',route=>route.fulfill({status:503,contentType:'application/problem+json',body:JSON.stringify({code:'storage_unavailable'})}));
  await page.getByRole('button',{name:'Год',exact:true}).click();
  await expect(page.getByRole('alert')).toBeVisible();
  await expect(page.getByRole('button',{name:'Неделя',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(page.locator('.period-navigation p')).toHaveText(dates!);
  await page.getByRole('button',{name:'По дням',exact:true}).click();
  await expect(page.locator('.diary')).toHaveAttribute('aria-busy','false');
  await expect(page.getByRole('button',{name:'Авто',exact:true})).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:'Свой период',exact:true}).click();
  await page.getByLabel('Начало периода',{exact:true}).fill('2026-01-01');
  await page.getByRole('button',{name:'Показать',exact:true}).click();
  await expect(page.locator('.diary')).toHaveAttribute('aria-busy','false');
  await expect(page.getByLabel('Начало периода',{exact:true})).toHaveValue('2026-01-01');
  await expect(page.locator('.period-navigation p')).toHaveText(dates!);
});

test('группы и прокрутка: исходные AM/PM, фокус, симметрия, RU/EN и пять лет',async({page,request},testInfo)=>{
  test.setTimeout(60000);
  await register(page,request);
  await add(page);
  for(const [date,period,pef] of [['2026-10-29','pm','520'],['2026-10-28','am','470'],['2026-10-27','pm','510']]) {
    await page.getByRole('button',{name:'Добавить измерение',exact:true}).first().click();
    await page.getByLabel('Дата',{exact:true}).fill(date!);
    await page.getByLabel('Период',{exact:true}).selectOption(period!);
    await page.getByLabel('ПСВ, л/мин',{exact:true}).fill(pef!);
    await page.getByRole('button',{name:'Сохранить измерение',exact:true}).click();
    await expect(page.getByRole('dialog')).toHaveCount(0);
  }
  await page.getByRole('button',{name:'Свой период',exact:true}).click();
  await page.getByLabel('Начало периода',{exact:true}).fill('2026-10-23');
  await page.getByLabel('Конец периода',{exact:true}).fill('2026-10-29');
  await page.getByRole('button',{name:'Показать',exact:true}).click();
  await page.getByRole('button',{name:'Столбчатая',exact:true}).click();
  const bars=page.locator('[data-sample-bar]');
  await expect(bars).toHaveCount(4);
  const widths=await bars.evaluateAll(nodes=>nodes.map(el=>Number(el.getAttribute('width'))));
  expect(widths).toEqual([11,11,11,11]);
  const am=page.getByRole('button',{name:/29 октября.*Утро.*480/});
  const pm=page.getByRole('button',{name:/29 октября.*Вечер.*520/});
  await am.click();
  await expect(page.getByRole('region',{name:'Подробности точки'})).toContainText('480');
  await page.getByRole('button',{name:'Закрыть подробности',exact:true}).click();
  await expect(am).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect(pm).toBeFocused();
  await page.keyboard.press('Space');
  await expect(page.getByRole('region',{name:'Подробности точки'})).toContainText('520');
  await page.getByRole('button',{name:'Закрыть подробности',exact:true}).click();
  for(const language of ['ru','en']) {
    if(language==='en') await page.getByRole('button',{name:'RU / EN',exact:true}).click();
    for(const width of [320,390,768,1280]) {
      await page.setViewportSize({width,height:width<500?844:900});
      await page.locator('.chart-section h3').scrollIntoViewIfNeeded();
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      const layout=await page.locator('.chart-layout').boundingBox();
      const type=await page.getByRole('group',{name:language==='ru'?'Тип диаграммы':'Chart type'}).boundingBox();
      expect(type!.y).toBeGreaterThanOrEqual(layout!.y+layout!.height);
      await page.screenshot({path:testInfo.outputPath(`groups-${language}-${width}.png`)});
    }
  }
  await page.getByRole('button',{name:'Custom range',exact:true}).click();
  await page.getByLabel('Period start',{exact:true}).fill('2021-01-01');
  await page.getByLabel('Period end',{exact:true}).fill('2025-12-31');
  await page.getByRole('button',{name:'Show',exact:true}).click();
  await page.getByRole('button',{name:'By day',exact:true}).click();
  await expect(page.locator('.chart-kind')).toHaveText('By day');
  await expect(page.locator('.chart-navigation')).toHaveCount(0);
  expect(await page.locator('.chart-point').count()).toBeLessThan(50);
});

async function checkWeekChartSwitch(page: Page) {
  await page.setViewportSize({width: 360, height: 800});
  await page.getByRole("button", {name: "RU / EN", exact: true}).click();
  await page.getByRole("button", {name: "Неделя", exact: true}).click();
  await page.getByRole("button", {name: "Авто", exact: true}).click();
  const dialog = page.getByRole("dialog");
  await page.getByRole("button", {name: "Добавить измерение", exact: true}).first().click();
  const today = await dialog.getByLabel("Дата", {exact: true}).evaluate((input: HTMLInputElement) => input.value);
  const firstDay = new Date(`${today}T12:00:00Z`);
  firstDay.setUTCDate(firstDay.getUTCDate() - 6);
  await dialog.getByLabel("ПСВ, л/мин", {exact: true}).fill("500");
  await dialog.getByRole("button", {name: "Сохранить измерение", exact: true}).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator(".today-slots")).toContainText("500");
  await expect(page.locator(".diary")).toHaveAttribute("aria-busy", "false");
  await add(page, firstDay.toISOString().slice(0, 10));
  await expect(page.locator(".history-day")).toHaveCount(2);

  const week = page.getByRole("button", {name: "Неделя", exact: true});
  const auto = page.getByRole("button", {name: "Авто", exact: true});
  const lines = page.getByRole("button", {name: "Линейная", exact: true});
  const bars = page.getByRole("button", {name: "Столбчатая", exact: true});
  const left = page.getByRole("button", {name: "Прокрутить влево"});
  const right = page.getByRole("button", {name: "Прокрутить вправо"});
  await expect(week).toHaveAttribute("aria-pressed", "true");
  await expect(auto).toHaveAttribute("aria-pressed", "true");
  await lines.click();
  const viewport = page.locator(".chart-viewport");
  await expect(left).toBeVisible();
  await viewport.evaluate(element => { element.scrollLeft = element.scrollWidth; });
  await expect(right).toBeDisabled();
  await left.click();
  await right.click();
  await expect(right).toBeDisabled();

  await bars.click();
  await expect(bars).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("[data-sample-bar]")).toHaveCount(2);
  const short = new Intl.DateTimeFormat("ru", {day: "numeric", month: "short", timeZone: "UTC"});
  await expect(page.locator(".chart-visible")).toContainText(
    `${short.format(firstDay)} - ${short.format(new Date(`${today}T12:00:00Z`))}`,
  );
  await expect(week).toHaveAttribute("aria-pressed", "true");
  await expect(auto).toHaveAttribute("aria-pressed", "true");
}

test('дневные составные столбики: цвета AM/PM снизу вверх и тонкий одиночный замер',async({page,request},testInfo)=>{
  await register(page,request);
  for(const [date,period,pef] of [['2026-10-27','am','420'],['2026-10-27','pm','540'],['2026-10-28','am','240'],['2026-10-28','pm','250'],['2026-10-29','am','540'],['2026-10-30','pm','420']]) {
    await page.getByRole('button',{name:'Добавить измерение',exact:true}).first().click();
    await page.getByLabel('Дата',{exact:true}).fill(date!);
    await page.getByLabel('Период',{exact:true}).selectOption(period!);
    await page.getByLabel('ПСВ, л/мин',{exact:true}).fill(pef!);
    await page.getByRole('button',{name:'Сохранить измерение',exact:true}).click();
    await expect(page.getByRole('dialog')).toHaveCount(0);
  }
  await page.locator('.diary-heading').getByRole('button',{name:'Профиль',exact:true}).click();
  await page.getByRole('button',{name:'Настроить ПСВ',exact:true}).click();
  await page.getByLabel('Режим сравнения',{exact:true}).selectOption('personal');
  await page.getByLabel('Лучшая личная ПСВ, л/мин',{exact:true}).fill('600');
  await page.getByRole('button',{name:'Проверить изменения',exact:true}).click();
  await page.getByRole('dialog').getByRole('button',{name:'Сохранить',exact:true}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.getByRole('button',{name:'Дневник',exact:true}).click();
  await page.getByRole('button',{name:'Свой период',exact:true}).click();
  await page.getByLabel('Начало периода',{exact:true}).fill('2026-10-18');
  await page.getByLabel('Конец периода',{exact:true}).fill('2026-11-01');
  await page.getByRole('button',{name:'Показать',exact:true}).click();
  await page.getByRole('button',{name:'Столбчатая',exact:true}).click();
  await expect(page.locator('[data-sample-bar=day]')).toHaveCount(4);
  const parts=await page.locator('[data-day-part]').evaluateAll(nodes=>nodes.map(n=>({period:n.getAttribute('data-day-part'),fill:n.getAttribute('fill')})));
  expect(parts).toEqual([{period:'am',fill:'#e4bd62'},{period:'pm',fill:'#76a891'},{period:'am pm',fill:'#b65e54'},{period:'am',fill:'#76a891'},{period:'pm',fill:'#e4bd62'}]);
  expect(await page.locator('[data-sample-bar=day]').evaluateAll(nodes=>nodes.map(n=>n.getAttribute('width')))).toEqual(['18','18','14','14']);
  await page.getByRole('button',{name:/29 октября.*540/}).click();
  await expect(page.getByRole('region',{name:'Подробности точки'})).toContainText('540');
  await page.getByRole('button',{name:'Закрыть подробности',exact:true}).click();
  for(const width of [390,1280]) {
    await page.setViewportSize({width,height:width===390?844:900});
    for(const lang of ['ru','en']) {
      if(lang==='en')await page.getByRole('button',{name:'RU / EN',exact:true}).click();
      await page.locator('.chart-section').screenshot({path:testInfo.outputPath(`daily-stack-${lang}-${width}.png`)});
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    }
    await page.getByRole('button',{name:'RU / EN',exact:true}).click();
  }
});

test('месячный тип, подсказка обновления, ограничение краёв и пробел с перетаскиванием',async({page,request},testInfo)=>{
  await register(page,request);
  await expect(page.getByRole('button',{name:'← Раньше',exact:true})).toBeDisabled();
  for(const date of ['2026-08-01','2026-10-29']) {
    await page.getByRole('button',{name:'Добавить измерение',exact:true}).first().click();
    await page.getByLabel('Дата',{exact:true}).fill(date);
    await page.getByLabel('ПСВ, л/мин',{exact:true}).fill('480');
    await page.getByRole('button',{name:'Сохранить измерение',exact:true}).click();
    await expect(page.getByRole('dialog')).toHaveCount(0);
  }
  await expect(page.getByRole('button',{name:'← Раньше',exact:true})).toBeEnabled();
  const help=page.getByRole('button',{name:'Когда обновлять данные?',exact:true});
  await help.hover();await expect(page.getByRole('tooltip')).toBeVisible();
  await help.focus();await page.keyboard.press('Escape');await expect(page.getByRole('tooltip')).toHaveCount(0);
  await help.click();await expect(page.getByRole('tooltip')).toBeVisible();
  await page.getByRole('button',{name:'Год',exact:true}).click();
  await page.getByRole('button',{name:'По месяцам',exact:true}).click();
  await expect(page.getByRole('group',{name:'Тип диаграммы'})).toBeVisible();
  await page.getByRole('button',{name:'Столбчатая',exact:true}).click();
  await page.getByRole('button',{name:'Неделя',exact:true}).click();
  await expect(page.getByRole('button',{name:'Столбчатая',exact:true})).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:'Год',exact:true}).click();
  await expect(page.getByRole('button',{name:'Столбчатая',exact:true})).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:'Линейная',exact:true}).click();
  await page.getByRole('button',{name:'Свой период',exact:true}).click();
  await page.getByLabel('Начало периода',{exact:true}).fill('2026-08-01');
  await page.getByLabel('Конец периода',{exact:true}).fill('2026-10-29');
  await page.getByRole('button',{name:'Показать',exact:true}).click();
  await page.getByRole('button',{name:'По дням',exact:true}).click();
  await expect(page.locator('.chart-kind')).toHaveText('По дням');
  await page.setViewportSize({width:1280,height:900});
  const viewport=page.locator('.chart-viewport');await viewport.scrollIntoViewIfNeeded();
  const left=page.getByRole('button',{name:'Прокрутить влево',exact:true}),right=page.getByRole('button',{name:'Прокрутить вправо',exact:true});
  await viewport.evaluate(el=>{el.scrollLeft=el.scrollWidth;});
  await expect(right).toBeDisabled();
  const box=(await viewport.boundingBox())!;
  const original=await viewport.evaluate(el=>el.scrollLeft);
  const vertical=await page.evaluate(()=>scrollY);
  await page.mouse.move(box.x+box.width/2,box.y+100);
  await page.keyboard.down('Space');await expect(viewport).toHaveClass(/chart-grab/);
  await page.mouse.down();await expect(viewport).toHaveClass(/chart-dragging/);
  await page.mouse.move(box.x+box.width/2+80,box.y+100,{steps:8});
  await page.mouse.up();await page.keyboard.up('Space');
  await expect.poll(()=>viewport.evaluate(el=>el.scrollLeft)).toBeCloseTo(original-80,0);
  expect(await page.evaluate(()=>scrollY)).toBe(vertical);
  await expect(page.locator('.chart-details')).toHaveCount(0);
  await expect(viewport).not.toHaveClass(/chart-(grab|dragging)/);
  await viewport.evaluate(el=>{el.scrollLeft=0;});
  await expect(left).toBeDisabled();
  await viewport.evaluate(el=>{el.scrollLeft=el.scrollWidth;});
  await expect(right).toBeDisabled();
  await page.getByRole('button',{name:'RU / EN',exact:true}).click();
  await expect(page.getByRole('group',{name:'Chart type'})).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  await page.getByRole('button',{name:'When should I refresh?',exact:true}).click();
  await expect(page.getByRole('tooltip')).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  const tooltip=(await page.getByRole('tooltip').boundingBox())!;
  expect(tooltip.x).toBeGreaterThanOrEqual(0);
  expect(tooltip.x+tooltip.width).toBeLessThanOrEqual(390);
  await page.screenshot({path:testInfo.outputPath('refresh-help-en-phone.png')});
});

test('края графика совпадают с данными и нативными концами полосы прокрутки',async({page,request},testInfo)=>{
  await register(page,request);
  for(const date of ['2026-08-01','2026-10-29'])await add(page,date);
  await page.getByRole('button',{name:'Год',exact:true}).click();
  const viewport=page.locator('.chart-viewport');
  for(const appearance of ['Линейная','Столбчатая']) {
    await page.getByRole('button',{name:appearance,exact:true}).click();
    await expect(page.locator('.chart-kind')).toHaveText('По месяцам');
    // Только август–октябрь с внутренним пустым сентябрём; в сводке все 12 месяцев.
    await expect(page.locator('.chart-plot .chart-point')).toHaveCount(3);
    await expect(page.locator('[data-month-summary]')).toHaveCount(12);
    await viewport.evaluate(el=>{el.scrollLeft=0;});
    await expect.poll(()=>viewport.evaluate(el=>el.scrollLeft)).toBe(0);
    await expect.poll(()=>viewport.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
    await viewport.scrollIntoViewIfNeeded();
    await page.locator('.chart-section').screenshot({path:testInfo.outputPath(`monthly-${appearance==='Линейная'?'lines':'bars'}.png`)});
  }
  await page.getByRole('button',{name:'По дням',exact:true}).click();
  await expect(page.locator('.chart-kind')).toHaveText('По дням');
  for(const appearance of ['Линейная','Столбчатая']) {
    await page.getByRole('button',{name:appearance,exact:true}).click();
    const left=page.getByRole('button',{name:'Прокрутить влево',exact:true});
    const right=page.getByRole('button',{name:'Прокрутить вправо',exact:true});
    await viewport.scrollIntoViewIfNeeded();
    await viewport.evaluate(el=>{el.scrollLeft=0;});
    await expect(left).toBeDisabled();await expect(right).toBeEnabled();
    // Последовательные нативные попытки сдвига за край не вызывают отскока.
    const samples=await viewport.evaluate(async el=>{
      const values=[];
      for(let i=0;i<8;i++) {
        el.scrollLeft=-80;
        await new Promise(requestAnimationFrame);
        values.push(el.scrollLeft);
      }
      return values;
    });
    expect(samples).toEqual(Array(8).fill(0));
    await expect(page.locator('.chart-visible')).toContainText('1 авг.');
    await viewport.evaluate(el=>{el.scrollLeft=el.scrollWidth;});
    await expect(right).toBeDisabled();
    await expect.poll(()=>viewport.evaluate(el=>Math.abs(el.scrollWidth-el.clientWidth-el.scrollLeft))).toBeLessThanOrEqual(1);
    await expect(page.locator('.chart-visible')).toContainText('29 окт.');
    await page.locator('.chart-section').screenshot({path:testInfo.outputPath(`daily-${appearance==='Линейная'?'lines':'bars'}.png`)});
  }
  // Пересчёт ширины сохраняет настоящий правый конец, а не прежний запас пустоты.
  await page.setViewportSize({width:390,height:844});
  await expect.poll(()=>viewport.evaluate(el=>Math.abs(el.scrollWidth-el.clientWidth-el.scrollLeft))).toBeLessThanOrEqual(1);
  await page.getByRole('button',{name:'Год',exact:true}).click();
  await page.getByRole('button',{name:'По месяцам',exact:true}).click();
  await expect(page.locator('.chart-plot .chart-point')).toHaveCount(3);
  expect(await viewport.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await page.getByRole('button',{name:'RU / EN',exact:true}).click();
  await expect(page.locator('.chart-kind')).toHaveText('By month');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.locator('.chart-section').screenshot({path:testInfo.outputPath('monthly-en-phone.png')});
  if (testInfo.project.name === "mobile-chromium") {
    await checkWeekChartSwitch(page);
  }
});

test("подробности измерения: ширина карточки, поля симптомов и счётчик комментария", async ({ page, request, isMobile }, testInfo) => {
  await register(page, request);
  await page.getByRole("button", { name: "Добавить измерение", exact: true }).first().click();
  await page.getByLabel("ПСВ, л/мин", { exact: true }).fill("480");
  await page.getByText("Добавить подробности", { exact: true }).last().click();
  const form = page.getByRole("dialog");
  const cough = form.getByText("Кашель", { exact: true });
  const nextRow = form.getByText(isMobile ? "Одышка" : "Свистящее дыхание", { exact: true });
  const firstBox = (await cough.boundingBox())!;
  const nextBox = (await nextRow.boundingBox())!;
  const rowGap = nextBox.y - (firstBox.y + firstBox.height);
  expect(firstBox.height).toBeGreaterThanOrEqual(44);
  expect(rowGap).toBeGreaterThanOrEqual(0);
  expect(rowGap).toBeLessThanOrEqual(6);
  await cough.click();
  await expect(form.getByRole("checkbox", { name: "Кашель", exact: true })).toBeChecked();

  const limit = constraints.comment.maxCodePoints;
  const comment = form.getByLabel("Комментарий", { exact: true });
  await expect(form.getByText(`0 из ${limit}`, { exact: true })).toBeVisible();
  await expect(comment).toHaveAccessibleDescription(`0 из ${limit}`);
  await comment.fill("После сна.");
  await expect(comment).toHaveAccessibleDescription(`10 из ${limit}`);
  expect(await form.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await form.screenshot({ path: testInfo.outputPath("measurement-form.png") });
  const raw = "\nПервый\nобычная строка\n\n \t\n\nВторой\n";
  await comment.fill(raw);
  await expect(comment).toHaveValue(raw);
  await expect(comment).toHaveAccessibleDescription(`${Array.from(raw).length} из ${limit}`);
  await page.getByRole("button", { name: "Сохранить измерение", exact: true }).click();
  await expect(form).toHaveCount(0);
  const card = page.locator(".today-slots .measurement-row").filter({
    has: page.getByRole("button", { name: "Редактировать", exact: true }),
  });
  const details = card.locator("details");
  const text = details.locator(".comment");
  if (!await text.isVisible()) await details.locator("summary").click();
  await expect(text).toBeVisible();
  const commentBox = (await text.boundingBox())!;
  const deleteBox = (await card.getByRole("button", { name: "Удалить", exact: true }).boundingBox())!;
  expect(commentBox.y).toBeGreaterThan(deleteBox.y + deleteBox.height);
  expect(commentBox.x + commentBox.width).toBeCloseTo(deleteBox.x + deleteBox.width, 0);
  await card.screenshot({ path: testInfo.outputPath("measurement-card.png") });

  await page.reload();
  await page.getByRole("button", { name: "Редактировать", exact: true }).first().click();
  await expect(comment).toHaveValue("Первый\nобычная строка\n\nВторой");
  const extreme = "\n".repeat(limit - 1) + "Z";
  await comment.fill(extreme);
  await expect(comment).toHaveValue(extreme);
  await expect(comment).toHaveAccessibleDescription(`${limit} из ${limit}`);
  await page.getByRole("button", { name: "Сохранить измерение", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("button", { name: "RU / EN" }).click();
  await page.getByRole("button", { name: "Edit", exact: true }).first().click();
  const englishComment = page.getByLabel("Comment", { exact: true });
  await expect(englishComment).toHaveValue("Z");
  await expect(englishComment).toHaveAccessibleDescription(`1 of ${limit}`);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

test("PDF: реальная очередь, возврат, RU/EN и повтор скачивания без нового задания", async ({page,request})=>{
  await register(page,request);
  await add(page);
  await page.getByRole("button",{name:"Год",exact:true}).click();
  await page.getByRole("button",{name:"По месяцам",exact:true}).click();
  const arrangement=await page.locator(".period-section").evaluate(section=>{
    const chart=section.querySelector(".chart-section")!;
    const reports=section.querySelector(".report-panel")!;
    const monthly=section.querySelector(".monthly-summary")!;
    return Boolean(chart.compareDocumentPosition(reports)&Node.DOCUMENT_POSITION_FOLLOWING)
      && Boolean(reports.compareDocumentPosition(monthly)&Node.DOCUMENT_POSITION_FOLLOWING);
  });
  expect(arrangement).toBe(true);
  await page.getByRole("button",{name:"Настроить отчёт",exact:true}).click();
  const dialog=page.getByRole("dialog");
  await expect(dialog.getByLabel("Включить комментарии")).toBeChecked();
  await dialog.getByLabel("Имя в отчёте").fill("Синтетический PDF 🌿");
  let creates=0;
  page.on("request",req=>{if(req.method()==="POST"&&new URL(req.url()).pathname==="/api/v1/reports")creates++;});
  await dialog.getByRole("button",{name:"Сформировать PDF",exact:true}).click();
  await expect(dialog.getByText("PDF готов",{exact:true})).toBeVisible({timeout:20000});
  await expect(page.locator(".report-header .report-download button")).toHaveClass(/report-download-unread/);
  const downloaded=page.waitForEvent("download");
  const acknowledged=page.waitForResponse(response=>response.request().method()==="POST"&&
    new URL(response.url()).pathname.endsWith("/downloaded")&&response.ok());
  await dialog.getByRole("button",{name:"Скачать PDF",exact:true}).click();
  const file=await downloaded;
  expect(file.suggestedFilename()).toMatch(/^ПикДневник-отчёт_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.pdf$/);
  expect(await file.failure()).toBeNull();
  await acknowledged;
  await expect(page.locator(".report-header .report-download button")).not.toHaveClass(/report-download-unread/);
  await expect(dialog.getByText("PDF готов",{exact:true})).toHaveCount(0);
  await dialog.getByRole("button",{name:"Закрыть",exact:true}).click();
  await expect(page.getByRole("button",{name:"Настроить отчёт",exact:true})).toBeFocused();
  await page.reload();
  // После перезагрузки выбираем диапазон с фикстурой независимо от текущей недели.
  await page.getByRole("button",{name:"Год",exact:true}).click();
  await page.getByRole("button",{name:"По месяцам",exact:true}).click();
  await page.getByRole("button",{name:"Настроить отчёт",exact:true}).click();
  await expect(dialog.getByRole("button",{name:"Скачать PDF",exact:true})).toBeVisible();
  await expect(dialog.getByText("PDF готов",{exact:true})).toHaveCount(0);
  await dialog.getByRole("button",{name:"RU / EN",exact:true}).click();
  await expect(dialog.getByText("PDF ready",{exact:true})).toHaveCount(0);
  const second=page.waitForEvent("download");
  await dialog.getByRole("button",{name:"Download PDF",exact:true}).click();
  const repeated=await second;
  expect(repeated.suggestedFilename()).toBe(
    file.suggestedFilename().replace(/^ПикДневник-отчёт_/, "PikDnevnik-report_"),
  );
  expect(await repeated.failure()).toBeNull();
  expect(creates).toBe(1);
  await expect(dialog.getByRole("button",{name:"Close",exact:true})).toBeEnabled();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button",{name:"Configure report",exact:true})).toBeFocused();
  const compact=page.getByRole("region",{name:"PDF report",exact:true});
  const readyTime=compact.locator("time");
  const oldStamp=(await readyTime.getAttribute("datetime"))!;
  const accepted=page.waitForRequest(req=>req.method()==="POST"&&new URL(req.url()).pathname==="/api/v1/reports");
  await page.getByRole("button",{name:"Quick report",exact:true}).click();
  expect((await accepted).postDataJSON().include_comments).toBe(false);
  // The previous ready stays downloadable while the new job is active.
  await expect(compact.getByRole("button",{name:"Download PDF",exact:true})).toBeVisible();
  await expect(readyTime).not.toHaveAttribute("datetime",oldStamp,{timeout:20000});
  await expect(compact.getByText("PDF ready",{exact:true})).toBeVisible();
  const quickDownload=page.waitForEvent("download");
  await compact.getByRole("button",{name:"Download PDF",exact:true}).click();
  const quickFile=await quickDownload;
  const fileClock = /^PikDnevnik-report_\d{4}-\d{2}-\d{2}_(\d{2}-\d{2}-\d{2})\.pdf$/
    .exec(quickFile.suggestedFilename())?.[1];
  expect(fileClock).toBeDefined();
  await expect(readyTime).toContainText(fileClock!.replaceAll("-", ":"));
  expect(await quickFile.failure()).toBeNull();
  await expect(compact.getByText("PDF ready",{exact:true})).toHaveCount(0);
  expect(creates).toBe(2);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});
