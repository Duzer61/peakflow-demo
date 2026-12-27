import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { Overview } from "../src/admin/Overview";
import { adminEn } from "../src/admin/translations";
import { adminApi, type JournalEntry } from "../src/api/admin";
import i18n from "../src/locales";

test("the completed overview result unlocks broadcast even when the lookup cache is pending", async () => {
  await i18n.changeLanguage("en");
  const identity = "synthetic-owner";
  const operation: JournalEntry = {
    id: "synthetic-broadcast",
    kind: "broadcast",
    occurred_at: "2026-11-10T07:00:00Z",
    source: "admin",
    actor_id: identity,
    target_id: null,
    old_role: null,
    new_role: null,
    pdf_exempt: null,
    mail: { total: 2, pending: 2, accepted: 0, failed: 0, unknown: 0, skipped: 0 },
  };
  const overview = { total: 2, registrations: 2, active_users: 1, logins: 1, captcha_successful: 12345, tracking_started_at: null, broadcast: operation };
  const query = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  const overviewKey = ["admin", identity, "overview", 7];
  const storageKey = `peakflow.admin.broadcast.${identity}`;
  sessionStorage.setItem(storageKey, operation.id);
  query.setQueryData(overviewKey, overview);
  query.setQueryData(["admin", identity, "mail", operation.id], operation);
  query.setQueryData(["admin", identity, "journal", 1], { entries: [], has_next: false });

  try {
    render(<QueryClientProvider client={query}>
      <Overview api={adminApi(() => "")} identity={identity} accountEmail="owner@example.invalid" period={7} />
    </QueryClientProvider>);
    const broadcast = within(screen.getByRole("region", { name: adminEn.broadcast }));
    expect(screen.getByText(adminEn.captcha_successful)).toBeVisible();
    expect(screen.getByText((12345).toLocaleString("en"))).toBeVisible();
    const prepare = broadcast.getByRole("button", { name: adminEn.broadcastNew });
    expect(prepare).toBeDisabled();
    act(() => query.setQueryData(overviewKey, {
      ...overview,
      broadcast: {
        ...operation,
        mail: { total: 2, pending: 0, accepted: 1, failed: 0, unknown: 1, skipped: 0 },
      },
    }));
    expect(await broadcast.findByText(adminEn.acceptedHelp)).toBeVisible();
    expect(prepare).toBeEnabled();
    expect(broadcast.queryByText(adminEn.broadcastBusy)).not.toBeInTheDocument();
  } finally {
    sessionStorage.removeItem(storageKey);
    query.clear();
  }
});
