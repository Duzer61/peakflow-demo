import { unwrap } from "./auth";
import { createApiClient } from "./client";
import type { components } from "./schema";

type Schemas = components["schemas"];
export type AdminRole = Schemas["AdminRole"];
export type ActivityPeriod = Schemas["ActivityPeriod"];
export type AdminUser = Schemas["AdminUser"];
export type UserCard = Schemas["AdminUserCard"];
export type UsersQuery = Schemas["AdminUsersQuery"];
export type JournalEntry = Schemas["AdminJournalEntry"];
export type MailCounts = Schemas["AdminMailCounts"];
export type MailDraft = Schemas["AdminMailDraft"];
export type MailPreview = Schemas["AdminMailPreview"];
export type MailConfirm = Schemas["AdminMailConfirm"];

export function adminApi(csrf: () => string) {
  const client = createApiClient((input, init) => globalThis.fetch(input, init));
  const header = () => ({ "X-CSRF-Token": csrf() });
  const target = (account_id: string) => ({ header: header(), path: { account_id } });
  return {
    overview: (period_days: ActivityPeriod) => unwrap(client.GET("/api/v1/admin/overview", {
      params: { query: { period_days } },
    })),
    users: (body: UsersQuery) => unwrap(client.POST("/api/v1/admin/users", {
      params: { header: header() }, body,
    })),
    user: (account_id: string, period_days: ActivityPeriod) => unwrap(client.GET("/api/v1/admin/users/{account_id}", {
      params: { path: { account_id }, query: { period_days } },
    })),
    journal: (page: number) => unwrap(client.POST("/api/v1/admin/journal", {
      params: { header: header() }, body: { page },
    })),
    role: (id: string, body: Schemas["AdminRoleChange"]) =>
      unwrap(client.PUT("/api/v1/admin/users/{account_id}/role", { params: target(id), body })),
    quota: (id: string, body: Schemas["AdminQuotaChange"]) =>
      unwrap(client.PUT("/api/v1/admin/users/{account_id}/pdf-quota", { params: target(id), body })),
    delete: (id: string, body: Schemas["AdminDelete"]) =>
      unwrap(client.DELETE("/api/v1/admin/users/{account_id}", { params: target(id), body })),
    preview: (body: MailDraft) => unwrap(client.POST("/api/v1/admin/mail/preview", {
      params: { header: header() }, body,
    })),
    confirm: (body: MailConfirm) => unwrap(client.POST("/api/v1/admin/mail/confirm", {
      params: { header: header() }, body,
    })),
    mail: (operation_id: string) => unwrap(client.GET("/api/v1/admin/mail/{operation_id}", {
      params: { path: { operation_id } },
    })),
  };
}

export type AdminAPI = ReturnType<typeof adminApi>;
