import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { vi, test, expect } from "vitest";
import { App } from "../src/app/App";
import i18n from "../src/locales";

test("регистрация предупреждает о неподдерживаемом email только после отправки формы", async () => {
  sessionStorage.clear();
  await i18n.changeLanguage("ru");
  const warning = "До @ используйте латинские буквы, цифры или допустимые знаки.";
  const email = "иван@example.invalid";
  const fetcher = vi.fn(async (input: RequestInfo | URL) =>
    Response.json(String(input).endsWith("/registration/config")
      ? { registration_enabled: true }
      : { authenticated: false, profile: null, csrf_token: "synthetic-csrf" }),
  );
  vi.stubGlobal("fetch", fetcher);
  try {
    const user = userEvent.setup();
    render(<App />);
    const registerButton = await screen.findByRole("button", { name: "Создать аккаунт" });
    expect(screen.getByRole("contentinfo")).not.toHaveTextContent("Регистрация новых аккаунтов пока закрыта.");
    await user.click(registerButton);
    const emailInput = screen.getByLabelText("Email");
    await user.type(emailInput, email);
    await user.type(screen.getByLabelText("Пароль", { exact: true }), "Synthetic phrase 2026");
    await user.type(screen.getByLabelText("Повторите пароль"), "Synthetic phrase 2026");
    await user.click(screen.getByRole("checkbox", { name: "Принимаю условия сервиса «ПикДневник»" }));
    await user.click(screen.getByRole("checkbox", { name: "Даю согласие на обработку моих данных" }));
    expect(screen.queryByText(warning)).not.toBeInTheDocument();
    const requestsBeforeSubmit = fetcher.mock.calls.length;
    await user.click(screen.getByRole("button", { name: "Создать аккаунт" }));
    expect(await screen.findByText(warning)).toHaveAttribute("role", "alert");
    expect(fetcher).toHaveBeenCalledTimes(requestsBeforeSubmit);
    expect(emailInput).toHaveFocus();
    expect(emailInput).toHaveValue(email);
  } finally {
    vi.unstubAllGlobals();
  }
});

test("лимит регистрации исчезает по окончании отсчёта, сохраняя введённые данные", async () => {
  sessionStorage.clear();
  await i18n.changeLanguage("ru");
  const email = "synthetic@example.invalid";
  const password = "Synthetic phrase 2026";
  const registration = vi.fn(() =>
    Response.json({ code: "rate_limited" }, { status: 429, headers: { "Retry-After": "2" } }),
  );
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = input instanceof Request ? input.url : String(input);
    if (url.endsWith("/registration/config"))
      return Response.json({ registration_enabled: true });
    if (url.endsWith("/session"))
      return Response.json({ authenticated: false, profile: null, csrf_token: "synthetic-csrf" });
    if (url.endsWith("/auth/captcha"))
      return Response.json({ mode: "local", site_key: null });
    if (url.endsWith("/permits"))
      return Response.json({
        operation_id: "synthetic-id",
        permit: "synthetic-permit",
        expires_at: "2026-10-29T14:00:00Z",
      });
    if (url.endsWith("/auth/registration")) return registration();
    throw new Error("Unexpected request");
  }));
  try {
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Создать аккаунт" }));
    await user.type(screen.getByLabelText("Email"), email);
    await user.type(screen.getByLabelText("Пароль", { exact: true }), password);
    await user.type(screen.getByLabelText("Повторите пароль"), password);
    await user.click(screen.getByRole("checkbox", { name: "Принимаю условия сервиса «ПикДневник»" }));
    await user.click(screen.getByRole("checkbox", { name: "Даю согласие на обработку моих данных" }));
    const submit = screen.getByRole("button", { name: "Создать аккаунт" });

    vi.useFakeTimers();
    await act(async () => { fireEvent.click(submit); });
    expect(screen.getByRole("alert")).toHaveTextContent("Слишком много попыток");
    expect(submit).toBeDisabled();
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(screen.getByRole("status")).toHaveTextContent("Повтор через 1 с.");
    expect(screen.getByRole("alert")).toHaveTextContent("Слишком много попыток");
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(submit).toBeEnabled();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveValue(email);
    expect(screen.getByLabelText("Пароль", { exact: true })).toHaveValue(password);
    expect(screen.getByLabelText("Повторите пароль")).toHaveValue(password);
    expect(registration).toHaveBeenCalledTimes(1);

    registration.mockReturnValueOnce(
      Response.json({ code: "captcha_unavailable" }, {
        status: 503, headers: { "Retry-After": "2" },
      }),
    );
    await act(async () => { fireEvent.click(submit); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(submit).toBeEnabled();
    expect(screen.getByRole("alert")).toHaveTextContent("Проверка временно недоступна");
  } finally {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  }
});

test("вход сохраняет пароль при отказе проверки и не пишет его в storage", async () => {
  sessionStorage.clear();
  await i18n.changeLanguage("ru");
  const password = "éÉ!?éÉ!?éÉ!?éÉ!";
  const user = userEvent.setup();
  const fetcher = vi.fn(async (input: RequestInfo | URL) => {
    const url = input instanceof Request ? input.url : String(input);
    if (url.endsWith("/session"))
      return new Response(
        JSON.stringify({
          authenticated: false,
          profile: null,
          csrf_token: "synthetic-csrf",
        }),
        { headers: { "Content-Type": "application/json" } },
      );
    if (url.endsWith("/permits"))
      return new Response(
        JSON.stringify({
          operation_id: "synthetic-id",
          permit: "synthetic-permit",
          expires_at: "2026-10-29T14:00:00Z",
        }),
      );
    return new Response(JSON.stringify({ code: "captcha_unavailable" }), {
      status: 503,
    });
  });
  vi.stubGlobal("fetch", fetcher);
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Войти в дневник" }));
  await user.type(screen.getByLabelText("Email"), "synthetic@example.invalid");
  await user.type(screen.getByLabelText("Пароль"), password);
  await user.click(screen.getByRole("button", { name: "Войти" }));
  await waitFor(() =>
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Проверка временно недоступна",
    ),
  );
  expect(screen.getByLabelText("Пароль")).toHaveValue(password);
  expect(JSON.stringify(sessionStorage)).not.toContain(password);
  expect(JSON.stringify(localStorage)).not.toContain(password);
  vi.unstubAllGlobals();
});

test("потерянный ответ проверяется без повторного входа", async () => {
  sessionStorage.clear();
  await i18n.changeLanguage("ru");
  let logins = 0;
  let checks = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.endsWith("/registration/config"))
        return Response.json({ registration_enabled: false });
      if (url.endsWith("/auth/captcha"))
        return new Response(JSON.stringify({ mode: "local", site_key: null }));
      if (url.endsWith("/session"))
        return new Response(
          JSON.stringify({
            authenticated: false,
            profile: null,
            csrf_token: "synthetic-csrf",
          }),
        );
      if (url.endsWith("/permits"))
        return new Response(
          JSON.stringify({
            operation_id: "synthetic-id",
            permit: "synthetic-permit",
            expires_at: "2026-10-29T14:00:00Z",
          }),
        );
      if (url.endsWith("/auth/login")) {
        logins++;
        throw new Error("synthetic transport loss");
      }
      checks++;
      return new Response(JSON.stringify({ code: "operation_unknown" }), {
        status: 404,
      });
    }),
  );
  const user = userEvent.setup();
  render(<App />);
  await waitFor(() => expect(screen.getByRole("contentinfo")).toHaveTextContent("Регистрация новых аккаунтов пока закрыта."));
  await user.click(screen.getByRole("button", { name: "RU / EN" }));
  expect(screen.getByRole("contentinfo")).toHaveTextContent("New account registration is currently closed.");
  await user.click(screen.getByRole("button", { name: "RU / EN" }));
  await user.click(await screen.findByRole("button", { name: "Войти в дневник" }));
  await user.type(screen.getByLabelText("Email"), "synthetic@example.invalid");
  await user.type(screen.getByLabelText("Пароль"), "Synthetic phrase 2026");
  await user.click(screen.getByRole("button", { name: "Войти" }));
  await user.click(
    await screen.findByRole("button", { name: "Проверить результат" }),
  );
  await waitFor(() =>
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Результат пока неизвестен",
    ),
  );
  expect(logins).toBe(1);
  expect(checks).toBe(1);
  expect(screen.getByRole("button", { name: "Войти" })).toBeDisabled();
  expect(screen.getByLabelText("Пароль")).toHaveValue("Synthetic phrase 2026");
  vi.unstubAllGlobals();
});

test("смена языка сохраняет открытый ввод", async () => {
  sessionStorage.clear();
  await i18n.changeLanguage("ru");
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async (input: RequestInfo | URL) => Response.json(
        String(input).endsWith("/registration/config")
          ? { registration_enabled: true }
          : { authenticated: false, profile: null, csrf_token: "synthetic-csrf" },
      ),
    ),
  );
  const user = userEvent.setup();
  render(<App />);
  await user.click(
    await screen.findByRole("button", { name: "Создать аккаунт" }),
  );
  await user.type(screen.getByLabelText("Email"), "synthetic@example.invalid");
  await user.type(screen.getByLabelText("Пароль"), "Synthetic phrase 2026");
  await user.click(screen.getByRole("checkbox", { name: "Принимаю условия сервиса «ПикДневник»" }));
  await user.click(screen.getByRole("button", { name: "RU / EN" }));
  expect(screen.getByLabelText("Email")).toHaveValue(
    "synthetic@example.invalid",
  );
  expect(screen.getByLabelText("Password")).toHaveValue(
    "Synthetic phrase 2026",
  );
  expect(screen.getByRole("checkbox", { name: "I accept PikDnevnik’s terms" })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "I agree to the processing of my personal data" })).not.toBeChecked();
  const footer = within(screen.getByRole("contentinfo"));
  expect(footer.getByRole("link", { name: "Privacy Policy" })).toHaveAttribute("href", "/en/legal/privacy/");
  expect(footer.getByText(`© ${new Date().getUTCFullYear()} PikDnevnik`)).toBeVisible();
  expect(within(screen.getByRole("main")).getByRole("link", { name: "Privacy Policy" })).toHaveAttribute("target", "_blank");
  vi.unstubAllGlobals();
});

test("истечение сессии сохраняет черновик профиля для повторного входа", async () => {
  sessionStorage.clear();
  await i18n.changeLanguage("ru");
  let authenticated = true;
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async (input: RequestInfo | URL) => {
        const url = input instanceof Request ? input.url : String(input);
        if (url.includes("/diary/") || new URL(url).pathname.endsWith("/comparison")) return new Response(JSON.stringify({code: "storage_unavailable"}), {status: 503});
        return new Response(
          JSON.stringify({
            authenticated,
            profile: authenticated
              ? {
                  id: "synthetic-account",
                  email: "synthetic@example.invalid",
                  name: null,
                  revision: 1,
                }
              : null,
            csrf_token: "synthetic-csrf",
          }),
        );
      },
    ),
  );
  const user = userEvent.setup();
  render(<App />);
  await user.click(
    (await screen.findAllByRole("button", { name: "Профиль" }))[0]!,
  );
  await user.type(
    screen.getByLabelText("Имя (необязательно)"),
    "Draft nickname",
  );
  authenticated = false;
  window.dispatchEvent(new Event("focus"));
  await waitFor(() =>
    expect(screen.getByText(/Вход истёк. Войдите снова;/)).toBeVisible(),
  );
  expect(screen.getByLabelText("Имя (необязательно)")).toHaveValue(
    "Draft nickname",
  );
  vi.unstubAllGlobals();
});

test.each(["online", "сохранение профиля"])(
  "устаревший ответ сессии игнорируется после обновления через %s",
  async (trigger) => {
    sessionStorage.clear();
    await i18n.changeLanguage("ru");
    const accountId = "synthetic-account";
    const newerEmail = "newer@example.invalid";
    const newerCsrf = "synthetic-newer-csrf";
    const sessionResponse = (id: string, email: string, csrf: string) => Response.json({
      authenticated: true,
      profile: { id, email, name: null, revision: 1 },
      csrf_token: csrf,
    });
    let finishOlder!: (response: Response) => void;
    const older = new Promise<Response>(resolve => { finishOlder = resolve; });
    let sessionRequests = 0;
    const permits: Request[] = [];
    vi.stubGlobal("fetch", vi.fn(async (request: Request) => {
      const path = new URL(request.url).pathname;
      if (path.endsWith("/session")) {
        sessionRequests++;
        if (sessionRequests === 1)
          return sessionResponse(accountId, "initial@example.invalid", "synthetic-initial-csrf");
        if (sessionRequests === 2) return older;
        return sessionResponse(accountId, newerEmail, newerCsrf);
      }
      if (path.endsWith("/permits")) {
        permits.push(request);
        return Response.json({
          operation_id: "synthetic-id",
          permit: "synthetic-permit",
          expires_at: "2026-10-29T14:00:00Z",
        });
      }
      if (path.endsWith("/account")) return Response.json({});
      if (path.endsWith("/registration/config"))
        return Response.json({ registration_enabled: false });
      return Response.json({ code: "storage_unavailable" }, { status: 503 });
    }));
    try {
      const user = userEvent.setup();
      render(<StrictMode><App /></StrictMode>);
      await user.click((await screen.findAllByRole("button", { name: "Профиль" }))[0]!);
      expect(screen.getByText("initial@example.invalid")).toBeVisible();
      expect(sessionRequests).toBe(1);

      fireEvent(window, new Event("focus"));
      await waitFor(() => expect(sessionRequests).toBe(2));
      if (trigger === "online") {
        fireEvent(window, new Event("online"));
      } else {
        await user.type(screen.getByLabelText("Имя (необязательно)"), "Updated name");
        await user.click(screen.getByRole("button", { name: "Сохранить" }));
      }
      expect(await screen.findByText(newerEmail)).toBeVisible();
      expect(sessionRequests).toBe(3);

      await act(async () => finishOlder(
        sessionResponse("stale-account", "stale@example.invalid", "synthetic-stale-csrf"),
      ));
      expect(screen.getByText(newerEmail)).toBeVisible();

      const previousPermits = permits.length;
      await user.type(screen.getByLabelText("Имя (необязательно)"), " New draft");
      await user.click(screen.getByRole("button", { name: "Сохранить" }));
      await waitFor(() => expect(permits).toHaveLength(previousPermits + 1));
      const permit = permits.at(-1)!;
      expect(permit.headers.get("X-CSRF-Token")).toBe(newerCsrf);
      expect(await permit.json()).toMatchObject({ expected_account_id: accountId });
    } finally {
      vi.unstubAllGlobals();
    }
  },
);
