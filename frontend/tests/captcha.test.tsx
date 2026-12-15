import { afterEach, expect, test, vi } from "vitest";
import { captchaToken } from "../src/api/captcha";

afterEach(() => {
  delete window.smartCaptcha;
  vi.useRealTimers();
});

test("local and operator-disabled modes never load the external script", async () => {
  const before = document.querySelectorAll("script").length;
  expect(await captchaToken({ mode: "local", site_key: null })).toBe("local-success");
  expect(await captchaToken({ mode: "disabled", site_key: null })).toBeNull();
  expect(document.querySelectorAll("script").length).toBe(before);
});

test("an invisible check returns a fresh token and destroys the widget", async () => {
  const destroy = vi.fn();
  const events: Record<string, () => void> = {};
  let success: ((token: string) => void) | undefined;
  window.smartCaptcha = {
    render: vi.fn((_container, options) => {
      expect(options.invisible).toBe(true);
      success = options.callback;
      return 7;
    }),
    execute: vi.fn(() => { success!("synthetic-token"); }),
    destroy,
    subscribe: (_id, event, callback) => { events[event] = callback; return () => {}; },
  };
  expect(await captchaToken({ mode: "smartcaptcha", site_key: "synthetic-public" })).toBe("synthetic-token");
  expect(destroy).toHaveBeenCalledWith(7);
});

test("network failure rejects the action and removes the widget", async () => {
  const destroy = vi.fn();
  const events: Record<string, () => void> = {};
  window.smartCaptcha = {
    render: () => 8,
    execute: () => { events["network-error"]!(); },
    destroy,
    subscribe: (_id, event, callback) => { events[event] = callback; return () => {}; },
  };
  const before = document.body.childElementCount;
  await expect(captchaToken({ mode: "smartcaptcha", site_key: "synthetic-public" })).rejects.toMatchObject({ code: "captcha_unavailable" });
  expect(destroy).toHaveBeenCalledWith(8);
  expect(document.body.childElementCount).toBe(before);
});

test("closing the challenge rejects but its normal success can finish first", async () => {
  vi.useFakeTimers();
  let success: ((token: string) => void) | undefined;
  const events: Record<string, () => void> = {};
  window.smartCaptcha = {
    render: (_container, options) => { success = options.callback; return 9; },
    execute: () => { events["challenge-hidden"]!(); success!("synthetic-success"); },
    destroy: vi.fn(),
    subscribe: (_id, event, callback) => { events[event] = callback; return () => {}; },
  };
  expect(await captchaToken({ mode: "smartcaptcha", site_key: "synthetic-public" })).toBe("synthetic-success");
  await vi.runAllTimersAsync();
  expect(window.smartCaptcha.destroy).toHaveBeenCalledTimes(1);
});
