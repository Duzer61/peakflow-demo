import { expect, test } from '@playwright/test';

test('каркас доступен только с локальными ресурсами', async ({ page }) => {
  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url());
    if (url.hostname === '127.0.0.1') await route.continue();
    else await route.abort();
  });
  await page.goto('/?language=ru');
  await expect(page.getByRole('heading', { name: 'ПикДневник', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'RU / EN' }).click();
  const header = page.getByRole('banner');
  await expect(header.getByRole('heading', { name: 'PikDnevnik', exact: true })).toBeVisible();
  await expect(header.getByText('Peak flow diary', { exact: true })).toBeVisible();
});
