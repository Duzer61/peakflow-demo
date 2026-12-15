import { render, screen } from '@testing-library/react';
import { expect, test } from 'vitest';
import { App } from '../src/app/App';
import i18n from '../src/locales';

test.each([['ru', 'ПикДневник'], ['en', 'PikDnevnik']])('локальный каркас %s загружается без API', async (language, name) => {
  await i18n.changeLanguage(language);
  render(<App />);
  expect(screen.getByRole('heading', { name })).toBeVisible();
});
