import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { AccountForm } from "../src/app/AccountForm";
import i18n from "../src/locales";

test("подтверждение пароля останавливает регистрацию до запроса", async () => {
  await i18n.changeLanguage("ru");
  const submit = vi.fn(async () => false);
  const user = userEvent.setup();
  render(<AccountForm mode="registration" profile={null} disabled={false} onSubmit={submit} choose={vi.fn()} />);
  await user.type(screen.getByLabelText("Email"), "user@example.invalid");
  await user.type(screen.getByLabelText("Пароль", { exact: true }), "Synthetic registration phrase 2026");
  await user.type(screen.getByLabelText("Повторите пароль"), "Different synthetic phrase 2026");
  await user.click(screen.getByRole("checkbox", { name: "Принимаю условия сервиса «ПикДневник»" }));
  await user.click(screen.getByRole("checkbox", { name: /даю согласие/i }));
  await user.click(screen.getByRole("button", { name: "Создать аккаунт" }));
  expect(await screen.findByText("Пароли не совпадают")).toBeVisible();
  expect(submit).not.toHaveBeenCalled();
  await user.clear(screen.getByLabelText("Повторите пароль"));
  await user.click(screen.getByLabelText("Повторите пароль"));
  await user.paste("Synthetic registration phrase 2026");
  await user.click(screen.getByRole("button", { name: "Создать аккаунт" }));
  expect(submit).toHaveBeenCalledOnce();
});

test("документы и оба подтверждения доступны до отправки регистрации", async () => {
  await i18n.changeLanguage("ru");
  const submit = vi.fn(async () => false);
  const user = userEvent.setup();
  render(<AccountForm mode="registration" profile={null} disabled={false} onSubmit={submit} choose={vi.fn()} />);
  await user.type(screen.getByLabelText("Email"), "user@example.invalid");
  await user.type(screen.getByLabelText("Пароль", { exact: true }), "Synthetic registration phrase 2026");
  await user.type(screen.getByLabelText("Повторите пароль"), "Synthetic registration phrase 2026");

  const terms = screen.getByRole("checkbox", { name: "Принимаю условия сервиса «ПикДневник»" });
  const consent = screen.getByRole("checkbox", { name: /даю согласие/i });
  const button = screen.getByRole("button", { name: "Создать аккаунт" });
  expect(terms).not.toBeChecked();
  expect(consent).not.toBeChecked();
  expect(screen.getByRole("link", { name: "Пользовательское соглашение" })).toHaveAttribute("href", "/ru/legal/terms/");
  expect(screen.getByRole("link", { name: "Политика конфиденциальности" })).toHaveAttribute("target", "_blank");
  expect(screen.getByRole("link", { name: "Согласие на обработку персональных данных" })).toHaveAttribute("href", "/ru/legal/consent/");

  await user.click(button);
  expect(screen.getByText("Чтобы создать аккаунт, примите условия сервиса «ПикДневник».")).toBeVisible();
  expect(screen.getByText("Для регистрации нужно согласие на обработку данных.")).toBeVisible();
  await user.click(terms);
  await user.click(button);
  expect(submit).not.toHaveBeenCalled();
  expect(screen.getByLabelText("Email")).toHaveValue("user@example.invalid");
  await user.click(consent);
  await user.click(button);
  expect(submit).toHaveBeenCalledOnce();
});

test("email получает понятную ошибку и пробелы по краям не мешают отправке", async () => {
  await i18n.changeLanguage("ru");
  const submit = vi.fn(async () => false);
  const user = userEvent.setup();
  render(<AccountForm mode="recovery" profile={null} disabled={false} onSubmit={submit} choose={vi.fn()} />);
  await user.type(screen.getByLabelText("Email"), "missing-at.example.invalid");
  await user.click(screen.getByRole("button", { name: "Получить код" }));
  expect(await screen.findByText("Проверьте формат email: имя@домен.")).toBeVisible();
  expect(submit).not.toHaveBeenCalled();
  await user.clear(screen.getByLabelText("Email"));
  await user.type(screen.getByLabelText("Email"), "  user@example.invalid  ");
  await user.click(screen.getByRole("button", { name: "Получить код" }));
  expect(submit).toHaveBeenCalledWith(expect.objectContaining({ email: "user@example.invalid" }));
});
