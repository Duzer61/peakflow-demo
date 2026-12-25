import {expect,test} from '@playwright/test';
import {legalDocuments, legalPath, legalTitles} from '../../src/public/legal-routes';

test('корень объясняет назначение дневника и ведёт на обе страницы без JavaScript', async ({browser, baseURL}) => {
  if (!baseURL) throw new Error('E2E baseURL is required');
  const context = await browser.newContext({baseURL, javaScriptEnabled: false});
  try {
    const page = await context.newPage();
    await page.goto('/?utm_source=synthetic');
    await expect(page.getByRole('heading', {name: 'ПикДневник - бесплатный дневник пикфлоуметрии'})).toBeVisible();
    await expect(page).toHaveTitle('ПикДневник - дневник пикфлоуметрии онлайн');
    await expect(page.locator('meta[name=description]')).toHaveAttribute('content', 'Ведите бесплатный дневник пикфлоуметрии при бронхиальной астме. Записывайте ПСВ и симптомы, отслеживайте цветовые зоны и графики, скачивайте PDF-отчёты для врача.');
    await expect(page.locator('link[rel=canonical]')).toHaveAttribute('href', 'http://127.0.0.1:5173/');
    await expect(page.locator('head link[hreflang]')).toHaveCount(0);
    await expect(page.getByRole('main')).toContainText(/показания.*графики.*PDF/);
    await expect(page.getByRole('contentinfo').getByRole('link', {name: legalTitles.ru.privacy})).toHaveAttribute('href', legalPath('ru', 'privacy'));
    for (const [name, path] of [['О дневнике', '/ru/'], ['About the diary', '/en/']] as const) {
      await page.getByRole('link', {name, exact: true}).click();
      await expect(page).toHaveURL(path);
      await page.goBack();
    }
  } finally {
    await context.close();
  }
});

test('гостю видны назначение, обе ссылки и действия; React заменяет статический блок', async ({page}) => {
  await page.goto('/?language=ru');
  await expect(page.getByRole('button', {name: 'Войти в дневник', exact: true})).toBeVisible();
  await expect(page.getByRole('button', {name: 'Создать аккаунт', exact: true})).toBeVisible();
  await expect(page).toHaveTitle('ПикДневник - дневник пикфлоуметрии онлайн');
  await expect(page.getByRole('heading', {name: 'ПикДневник - бесплатный дневник пикфлоуметрии'})).toBeVisible();
  await expect(page.getByRole('link', {name: 'О дневнике', exact: true})).toHaveAttribute('href', '/ru/');
  await expect(page.getByRole('link', {name: 'About the diary', exact: true})).toHaveAttribute('href', '/en/');
  await expect(page.locator('.welcome-fallback')).toHaveCount(0);
  await page.getByRole('button', {name: 'RU / EN'}).click();
  await expect(page.getByRole('heading', {name: 'PikDnevnik - free peak flow diary'})).toBeVisible();
  await expect(page).toHaveTitle('PikDnevnik - peak flow diary');
  await page.getByRole('button', {name: 'Sign in to the diary', exact: true}).click();
  await expect(page.getByLabel('Password', {exact: true})).toBeVisible();
  await expect(page).toHaveTitle('PikDnevnik - sign in to your peak flow diary');
  await page.getByRole('button', {name: 'Back', exact: true}).click();
  await expect(page).toHaveTitle('PikDnevnik - peak flow diary');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('при недоступном API главная сохраняет гостевое описание и восстанавливается по кнопке', async ({page}) => {
  const sessionPath = '/api/v1/session';
  await page.route(sessionPath, route => route.abort('blockedbyclient'));
  await page.route('/api/v1/auth/registration/config', route => route.abort('blockedbyclient'));

  await page.goto('/?language=ru');
  await expect(page.getByRole('alert')).toHaveText('Не удалось проверить вход в дневник.');
  await expect(page.getByRole('heading', {name: 'ПикДневник - бесплатный дневник пикфлоуметрии'})).toBeVisible();
  await expect(page.getByRole('main')).toContainText(/показания.*графики.*PDF/);
  await expect(page.getByRole('link', {name: 'О дневнике', exact: true})).toHaveAttribute('href', '/ru/');
  await expect(page.getByRole('link', {name: 'About the diary', exact: true})).toHaveAttribute('href', '/en/');
  await expect(page.getByRole('button', {name: 'Войти в дневник', exact: true})).toHaveCount(0);
  await expect(page.getByRole('button', {name: 'Создать аккаунт', exact: true})).toHaveCount(0);

  await page.getByRole('button', {name: 'RU / EN'}).click();
  await expect(page.getByRole('heading', {name: 'PikDnevnik - free peak flow diary'})).toBeVisible();
  await expect(page.getByRole('alert')).toHaveText('Could not check whether you are signed in.');
  await expect(page.getByRole('main')).toContainText(/readings.*charts.*PDF/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

  await page.unroute(sessionPath);
  await page.getByRole('button', {name: 'Try loading again', exact: true}).click();
  await expect(page.getByRole('alert')).toHaveCount(0);
  await page.getByRole('button', {name: 'Sign in to the diary', exact: true}).click();
  await expect(page.getByLabel('Password', {exact: true})).toBeVisible();
});

test('пример измерений и ответы доступны гостю без JavaScript', async ({browser, baseURL, viewport}) => {
  if (!baseURL) throw new Error('E2E baseURL is required');
  const context = await browser.newContext({baseURL, viewport, javaScriptEnabled: false});
  try {
    const page = await context.newPage();
    for (const locale of [
      {
        path: '/ru/', example: 'Посмотреть пример', demo: 'Демонстрационные данные', faq: 'Частые вопросы',
        chartName: /одна линия/i, periods: ['У Утро', 'В Вечер'], readings: /4 ноября - Утро 420 л\/мин, Вечер 450 л\/мин/,
        method: 'Что такое пикфлоуметрия?', cost: 'Нужен ли аккаунт и сколько стоит дневник?',
        costAnswer: 'ПикДневник бесплатный. Аккаунт нужен, чтобы сохранять свои измерения и возвращаться к истории.',
      },
      {
        path: '/en/', example: 'See an example', demo: 'Demonstration data', faq: 'FAQ',
        chartName: /one line/i, periods: ['AM Morning', 'PM Evening'], readings: /4 November - Morning 420 L\/min, Evening 450 L\/min/,
        method: 'What is peak flow measurement?', cost: 'Do I need an account and how much does the diary cost?',
        costAnswer: 'PikDnevnik is free. You need an account to save your readings and view your history.',
      },
    ]) {
      await page.goto(locale.path);
      const language = locale.path === '/ru/' ? 'ru' : 'en';
      await expect(page.getByRole('contentinfo').getByRole('link', {name: legalTitles[language].privacy})).toHaveAttribute('href', legalPath(language, 'privacy'));
      const exampleLink = page.getByRole('link', {name: locale.example, exact: true});
      await expect(exampleLink).toBeVisible({timeout: 3000});
      await exampleLink.press('Enter');
      await expect(page).toHaveURL(`${locale.path}#example`);
      const example = page.locator('#example');
      await expect(example.getByText(locale.demo, {exact: true})).toBeVisible();
      await expect(example).toContainText('420');
      await expect(example).toContainText('450');
      const chart = example.getByRole('img', {name: locale.chartName});
      await expect(chart).toBeVisible();
      await expect(chart).toHaveJSProperty('complete', true);
      await expect(chart).toHaveAccessibleDescription(locale.readings);
      const size = viewport && viewport.width <= 640 ? 'phone' : 'desktop';
      const imagePath = `/peakflow-example-${locale.path.slice(1, 3)}-${size}.webp`;
      expect(await chart.evaluate((image: HTMLImageElement) => ({
        path: new URL(image.currentSrc).pathname, loaded: image.naturalWidth > 0,
      }))).toEqual({path: imagePath, loaded: true});
      await expect(example.locator('.about-legend li:nth-child(-n+2)')).toHaveText(locale.periods);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      if (size === 'phone') {
        const chartViewport = example.locator('.about-chart-viewport');
        await chartViewport.press('ArrowRight');
        await expect.poll(() => chartViewport.evaluate(element => element.scrollLeft)).toBeGreaterThan(0);
      }
      await expect(page.getByRole('link', {name: /sample PDF|пример PDF/i})).toHaveCount(0);

      await example.getByRole('link', {name: /зоны на графике|chart zones/}).press('Enter');
      await expect(page).toHaveURL(`${locale.path}#zones`);
      await expect(page.locator('#zones')).toBeVisible();
      await page.getByRole('link', {name: locale.faq, exact: true}).press('Enter');
      await expect(page).toHaveURL(`${locale.path}#faq`);
      const method = page.locator('#faq details').filter({hasText: locale.method});
      await expect(method.getByRole('link')).toHaveCount(2);
      const cost = page.locator('#faq details').filter({hasText: locale.cost});
      await cost.locator('summary').press('Enter');
      await expect(cost.getByText(locale.costAnswer, {exact: true})).toBeVisible();
    }
  } finally {
    await context.close();
  }
});

test('публичные RU/EN страницы работают без JavaScript; частная оболочка остаётся noindex',async({browser,request,baseURL})=>{
  if(!baseURL)throw new Error("E2E baseURL is required");
  const context=await browser.newContext({javaScriptEnabled:false,baseURL});
  const page=await context.newPage();
  await page.goto('/ru/');
  await expect(page.getByRole('heading',{name:'Бесплатный дневник пикфлоуметрии',exact:true})).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('lang','ru');
  await expect(page.getByRole('heading', {name: 'Покажите историю врачу'})).toBeVisible();
  await expect(page.getByText('Обсудите результаты измерений с врачом.', {exact: false})).toBeVisible();
  const references = page.locator('details').filter({hasText: 'Что такое пикфлоуметрия?'}).getByRole('link');
  await expect(references).toHaveText([
    'Как пользоваться пикфлоуметром (на русском)', 'Памятка NHS о пикфлоуметрии (на английском)',
  ]);
  await expect(references.nth(0)).toHaveAttribute('href', /^https:\/\/www\.krascmp\.ru\//);
  await expect(references.nth(1)).toHaveAttribute('href', 'https://www.nhs.uk/tests-and-treatments/peak-flow-test/');
  await context.route('https://**', route => route.fulfill({body: 'Reference material'}));
  await page.getByText('Чем личная ПСВ отличается от расчётной?', {exact: true}).click();
  const method = page.getByRole('link', {name: 'Методика Nunn и Gregg, BMJ, 1989'});
  for (const reference of [references.nth(0), references.nth(1), method]) {
    await expect(reference).toHaveAttribute('target', '_blank');
    const href = await reference.getAttribute('href');
    if (!href) throw new Error('Reference link requires an href');
    const popupPromise = page.waitForEvent('popup');
    await reference.click();
    const popup = await popupPromise;
    await expect(popup).toHaveURL(url => url.origin === new URL(href).origin);
    await expect(page).toHaveURL('/ru/');
    await popup.close();
  }
  await page.getByRole('link',{name:'English',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Free peak flow diary',exact:true})).toBeVisible();
  const origin = 'http://127.0.0.1:5173';
  for (const [language, name, title, description, login] of [
    ['en', 'PikDnevnik', 'PikDnevnik - free peak flow diary', /^Free online peak flow diary\..*charts.*PDF/, 'Sign in'],
    ['ru', 'ПикДневник', 'Бесплатный дневник пикфлоуметрии - ПикДневник', /^Бесплатный онлайн-дневник пикфлоуметрии\..*графики.*PDF/, 'Войти'],
  ] as const) {
    await expect(page).toHaveURL(`/${language}/`);
    await page.goto(`/${language}/?utm_source=synthetic`);
    await expect(page).toHaveTitle(title);
    await expect(page.getByRole('banner').getByRole('link', {name, exact: true})).toBeVisible();
    await expect(page.locator('link[rel=canonical]')).toHaveAttribute('href', `${origin}/${language}/`);
    await expect(page.locator('head link[hreflang]')).toHaveCount(3);
    for (const [locale, path] of [['ru', '/ru/'], ['en', '/en/'], ['x-default', '/ru/']] as const) {
      await expect(page.locator(`head link[rel=alternate][hreflang=${locale}]`)).toHaveAttribute('href', origin + path);
    }
    await expect(page.getByRole('link', {name: login, exact: true})).toHaveAttribute('href', `/?action=login&language=${language}`);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await expect(page.locator('meta[name=robots]')).toHaveAttribute('content','noindex, follow');
    await expect(page.locator('meta[name=description]')).toHaveAttribute('content',description);
    const metadata = page.locator('head script[type="application/ld+json"]');
    await expect(metadata).toHaveCount(1);
    expect(JSON.parse((await metadata.textContent()) ?? '')).toMatchObject({
      '@context': 'https://schema.org',
      '@type': 'WebApplication',
      name,
      url: `http://127.0.0.1:5173/${language}/`,
      inLanguage: language,
      description: expect.stringContaining(name),
      featureList: [expect.any(String), expect.any(String), expect.any(String), expect.any(String), expect.any(String)],
    });
    if (language === 'en') await page.getByRole('link', {name: 'Русский', exact: true}).click();
  }
  const privatePage=await request.get('/account');
  const privateHtml = await privatePage.text();
  expect(privateHtml).toContain('noindex, nofollow');
  expect(privateHtml).not.toContain('application/ld+json');
  expect(privateHtml).not.toContain('rel="canonical"');
  expect(privateHtml).not.toContain('welcome-fallback');
  await context.close();
});
test('публичная страница ведёт к рабочей форме регистрации',async({page})=>{
  await page.goto('/ru/');
  await expect(page.locator('footer')).not.toContainText('Регистрация новых аккаунтов пока закрыта.');
  await page.getByRole('link',{name:'Создать аккаунт',exact:true}).click();
  await expect(page.getByLabel('Пароль',{exact:true})).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});

test('robots.txt закрывает локальное демо от индексации', async ({request}) => {
  const robots = await request.get('/robots.txt');
  expect(robots.ok()).toBe(true);
  expect(await robots.text()).toBe('User-agent: *\nDisallow: /\n');
});

test('публичные ссылки содержат карточки предпросмотра в исходном HTML', async ({browser, baseURL, request}) => {
  if (!baseURL) throw new Error('E2E baseURL is required');
  const context = await browser.newContext({baseURL, javaScriptEnabled: false});
  const page = await context.newPage();
  const origin = 'http://127.0.0.1:5173';
  for (const [path, locale, imageLanguage, name, title] of [
    ['/', 'ru_RU', 'ru', 'ПикДневник', 'ПикДневник - бесплатный дневник пикфлоуметрии'],
    ['/ru/', 'ru_RU', 'ru', 'ПикДневник', 'Бесплатный дневник пикфлоуметрии - ПикДневник'],
    ['/en/', 'en_GB', 'en', 'PikDnevnik', 'PikDnevnik - free peak flow diary'],
  ] as const) {
    await page.goto(path);
    const imagePath = `/pikdnevnik-share-${imageLanguage}.jpg`;
    await expect(page.locator('meta[property="og:url"]')).toHaveAttribute('content', origin + path);
    await expect(page.locator('meta[property="og:locale"]')).toHaveAttribute('content', locale);
    await expect(page.locator('meta[property="og:title"]')).toHaveAttribute('content', title);
    await expect(page.locator('meta[property="og:site_name"]')).toHaveAttribute('content', name);
    await expect(page.locator('meta[property="og:description"]')).toHaveAttribute('content', /PDF/);
    await expect(page.locator('meta[property="og:image"]')).toHaveAttribute('content', origin + imagePath);
    await expect(page.locator('meta[property="og:image:alt"]')).toHaveAttribute('content', new RegExp(name));
    await expect(page.locator('meta[name="twitter:card"]')).toHaveAttribute('content', 'summary_large_image');
    const image = await request.get(imagePath);
    expect(image.ok()).toBe(true);
    expect(image.headers()['content-type']).toContain('image/jpeg');
  }
  await context.close();
});

test('при закрытой регистрации публичные страницы и вход доступны без ссылки на регистрацию', async ({page}) => {
  await page.route('/api/v1/auth/registration/config', route =>
    route.fulfill({json: {registration_enabled: false}}));
  for (const language of ['ru', 'en'] as const) {
    const config = page.waitForResponse('/api/v1/auth/registration/config', {timeout: 5000});
    await page.goto(`/${language}/`);
    await config;
    await expect(page.getByRole('heading', {level: 1})).toBeVisible();
    await expect(page.locator('footer')).not.toContainText(
      language === 'ru' ? 'Регистрация новых аккаунтов пока закрыта.' : 'New account registration is currently closed.',
    );
    await expect(page.getByRole('link', {
      name: language === 'ru' ? 'Создать аккаунт' : 'Create account', exact: true,
    })).toHaveCount(0);
  }
  await page.goto('/?action=registration&language=ru');
  await expect(page.getByRole('button', {name: 'Создать аккаунт', exact: true})).toHaveCount(0);
  await page.getByRole('button', {name: 'Войти в дневник', exact: true}).click();
  await expect(page.getByLabel('Пароль', {exact: true})).toBeVisible();
});

test('документы по ссылкам открываются отдельно и сохраняют черновик регистрации', async ({page, request}) => {
  await page.goto('/?action=registration&language=ru');
  await page.getByLabel('Email', {exact:true}).fill('documents@example.invalid');
  await expect(page.getByRole('heading', {name:'Пользовательское соглашение'})).toHaveCount(0);
  const opened = page.waitForEvent('popup');
  await page.getByRole('link', {name:'Пользовательское соглашение',exact:true}).click();
  const terms = await opened;
  await expect(terms.getByRole('heading', {name:'Пользовательское соглашение',level:1})).toBeVisible();
  await expect(terms.locator('html')).toHaveAttribute('lang', 'ru');
  await expect(terms).toHaveTitle('Пользовательское соглашение - ПикДневник');
  const english = await request.get('/en/legal/terms/');
  expect(english.ok()).toBe(true);
  const englishHtml = await english.text();
  expect(englishHtml).toContain('<h1>Terms of Use</h1>');
  expect(englishHtml).toContain('<title>Terms of Use - PikDnevnik</title>');
  const relatedDocuments = terms.getByRole('navigation', {name:'Документы'});
  await relatedDocuments.getByRole('link', {name:'Политика конфиденциальности'}).click();
  await expect(terms.getByRole('heading', {name:'Политика конфиденциальности',level:1})).toBeVisible();
  await relatedDocuments.getByRole('link', {name:'Согласие на обработку персональных данных'}).click();
  await expect(terms.getByRole('heading', {name:'Согласие на обработку персональных данных',level:1})).toBeVisible();
  await expect(terms.locator('meta[name=robots]')).toHaveAttribute('content', 'noindex, follow');
  expect(await terms.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await terms.close();
  await expect(page.getByLabel('Email', {exact:true})).toHaveValue('documents@example.invalid');
  await expect(page.getByRole('checkbox', {name:'Принимаю условия сервиса «ПикДневник»'})).not.toBeChecked();
});

test('документы на узком экране читаются без горизонтальной прокрутки', async ({page}) => {
  await page.setViewportSize({width:320, height:720});
  for (const language of ['ru', 'en'] as const) {
    for (const id of legalDocuments) {
      await page.goto(legalPath(language, id));
      await expect(page.getByRole('heading', {level:1, name:legalTitles[language][id]})).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    }
  }
});
