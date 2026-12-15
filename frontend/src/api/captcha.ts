import i18n from "../locales";
import { ApiError } from "./errors";
import type { components } from "./schema";

type Config = components["schemas"]["CaptchaConfig"];
type WidgetEvent = "challenge-hidden" | "network-error" | "javascript-error" | "token-expired";
type Widget = {
  render(container: HTMLElement, options: {
    sitekey: string; invisible: boolean; hl: string; callback: (token: string) => void;
  }): number;
  execute(id: number): void;
  destroy(id: number): void;
  subscribe(id: number, event: WidgetEvent, callback: () => void): () => void;
};

declare global {
  interface Window { smartCaptcha?: Widget }
}

const SCRIPT_URL = "https://smartcaptcha.cloud.yandex.ru/captcha.js?render=onload";
const SCRIPT_TIMEOUT_MS = 15_000;
const CHALLENGE_TIMEOUT_MS = 2 * 60_000;
let scriptLoading: Promise<Widget> | undefined;

function loadWidget(): Promise<Widget> {
  if (window.smartCaptcha) return Promise.resolve(window.smartCaptcha);
  if (scriptLoading) return scriptLoading;
  scriptLoading = new Promise<Widget>((resolve, reject) => {
    const script = document.createElement("script");
    const fail = () => {
      clearTimeout(timer);
      script.remove();
      scriptLoading = undefined;
      reject(new ApiError("captcha_unavailable"));
    };
    const timer = setTimeout(fail, SCRIPT_TIMEOUT_MS);
    script.src = SCRIPT_URL;
    script.async = true;
    script.onerror = fail;
    script.onload = () => {
      if (!window.smartCaptcha) { fail(); return; }
      clearTimeout(timer);
      resolve(window.smartCaptcha);
    };
    document.head.append(script);
  });
  return scriptLoading;
}

export async function captchaToken(config: Config): Promise<string | null> {
  // Режим сообщает сервер; его проверка никогда не доверяет этому решению клиента.
  if (config.mode === "local") return "local-success";
  if (config.mode === "disabled") return null;
  if (config.mode !== "smartcaptcha" || !config.site_key) throw new ApiError("captcha_unavailable");
  const widget = await loadWidget();
  return new Promise<string>((resolve, reject) => {
    const container = document.createElement("div");
    document.body.append(container);
    let id: number | undefined;
    let finished = false;
    const subscriptions: (() => void)[] = [];
    const finish = (token?: string) => {
      if (finished) return;
      finished = true;
      clearTimeout(timer);
      window.removeEventListener("pagehide", cancel);
      try {
        subscriptions.forEach(unsubscribe => unsubscribe());
        if (id !== undefined) widget.destroy(id);
      } catch {
        // Сбой очистки внешнего виджета не оставляет отправку формы в ожидании.
      }
      container.remove();
      if (token) resolve(token);
      else reject(new ApiError("captcha_unavailable"));
    };
    const cancel = () => finish();
    const timer = setTimeout(cancel, CHALLENGE_TIMEOUT_MS);
    window.addEventListener("pagehide", cancel, { once: true });
    try {
      id = widget.render(container, {
        sitekey: config.site_key!, invisible: true,
        hl: i18n.language.startsWith("ru") ? "ru" : "en", callback: finish,
      });
      for (const event of ["network-error", "javascript-error", "token-expired"] as const) {
        subscriptions.push(widget.subscribe(id, event, cancel));
      }
      // На успехе hidden может предшествовать callback в том же проходе событий.
      subscriptions.push(widget.subscribe(id, "challenge-hidden", () => { setTimeout(cancel, 0); }));
      widget.execute(id);
    } catch { finish(); }
  });
}
