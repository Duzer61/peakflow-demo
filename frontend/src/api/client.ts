import createClient from "openapi-fetch";
import type { paths } from "./schema";

// Создание клиента не выполняет запросов. CSRF передаётся вызывающим сценарием;
// обработка неизвестного результата и чтения Query добавляются вместе с UI.
export function createApiClient(fetcher: typeof fetch = globalThis.fetch) {
  return createClient<paths>({
    fetch: fetcher,
    baseUrl: globalThis.location?.origin || "http://127.0.0.1:5173",
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
  });
}
