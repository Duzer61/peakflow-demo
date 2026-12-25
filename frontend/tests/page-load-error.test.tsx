import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { App } from "../src/app/App";
import i18n from "../src/locales";

vi.mock("../src/diary/ProfileSettings", () => {
  throw new TypeError("Failed to fetch dynamically imported module: /assets/ProfileSettings-old.js");
});
vi.mock("../src/diary/Diary", () => ({ Diary: () => null }));

test.each([
  ["ru", "Не удалось загрузить страницу", "Обновить страницу"],
  ["en", "Could not load the page", "Reload page"],
])("показывает восстановление после сбоя загрузки модуля (%s)", async (language, title, button) => {
  await i18n.changeLanguage(language);
  window.history.replaceState(null, "", "/account");
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    authenticated: true,
    profile: { id: "synthetic-account", email: "fixture@example.invalid", name: null, revision: 1 },
    csrf_token: "synthetic-csrf",
  }))));
  try {
    render(<App />);

    expect(await screen.findByRole("heading", { name: title })).toBeVisible();
    expect(screen.getByRole("button", { name: button })).toBeEnabled();
    expect(screen.queryByText(/ProfileSettings-old\.js/)).not.toBeInTheDocument();
  } finally {
    vi.unstubAllGlobals();
    window.history.replaceState(null, "", "/");
  }
});
