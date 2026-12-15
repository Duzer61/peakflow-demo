import { useEffect, useRef, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ApiError } from "../api/auth";

export const ADMIN_ROOT = "/admin";
export const ADMIN_USERS = ADMIN_ROOT + "/users";
export const MAIL_POLL_MS = 5_000;

export function errorCode(error: unknown) {
  return error instanceof ApiError ? error.code : "storage_unavailable";
}

export function accessDenied(error: unknown) {
  return ["admin_forbidden", "authentication_required"].includes(errorCode(error));
}

export function useAdminChanges() {
  const query = useQueryClient();
  return {
    changed: () => void query.invalidateQueries({ queryKey: ["admin"] }),
    checkAccess: (error: unknown) => {
      if (accessDenied(error)) {
        void query.invalidateQueries({ queryKey: ["session"] });
        void query.invalidateQueries({ queryKey: ["admin"] });
      }
    },
  };
}

export function FocusHeading({ children }: { children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, []);
  return <h2 ref={heading} tabIndex={-1}>{children}</h2>;
}

export function AdminError({ error, retry }: { error: unknown; retry?: () => void }) {
  const { t } = useTranslation();
  return <>
    <p className="error" role="alert">
      {t(`errors.${errorCode(error)}`, { defaultValue: t("errors.internal_error") })}
    </p>
    {retry && !accessDenied(error) && <button type="button" onClick={retry}>{t("retry")}</button>}
  </>;
}

export function DateTime({ value }: { value: string | null }) {
  const { t, i18n } = useTranslation();
  return value
    ? <time dateTime={value}>{new Intl.DateTimeFormat(i18n.language, {
      dateStyle: "medium", timeStyle: "short",
    }).format(new Date(value))}</time>
    : <span className="muted">{t("admin.noData")}</span>;
}

export function Pager({ page, hasNext, change }: {
  page: number; hasNext: boolean; change: (page: number) => void;
}) {
  const { t } = useTranslation();
  if (page === 1 && !hasNext) return null;
  return <div className="admin-pager">
    <button type="button" disabled={page === 1} onClick={() => change(page - 1)}>
      {t("admin.previous")}
    </button>
    <span role="status">{t("admin.page", { page })}</span>
    <button type="button" disabled={!hasNext} onClick={() => change(page + 1)}>
      {t("admin.next")}
    </button>
  </div>;
}
