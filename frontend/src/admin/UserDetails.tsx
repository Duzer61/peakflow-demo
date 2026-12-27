import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import type { ActivityPeriod, AdminAPI, AdminRole, JournalEntry, UserCard } from "../api/admin";
import { Modal } from "../diary/Modal";
import "../diary/diary.css";
import { ADMIN_USERS, AdminError, MAIL_POLL_MS, useAdminChanges } from "./common";
import { MailComposer } from "./MailComposer";
import { MailStatus } from "./MailStatus";
import { UserStats } from "./Users";

type ProtectedAction = "grantAdmin" | "revokeAdmin" | "delete";
const COPY_FEEDBACK_MS = 2_000;
const activityMetrics = {
  measurements_added: "added",
  measurements_updated: "updated",
  measurements_deleted: "removed",
  reports_ready: "reportsReady",
} as const;

export function UserDetails({ api, identity, role, target, period }: {
  api: AdminAPI; identity: string; role: AdminRole; target: string; period: ActivityPeriod;
}) {
  const { t } = useTranslation();
  const result = useQuery({
    queryKey: ["admin", identity, "user", target, period],
    queryFn: () => api.user(target, period),
    placeholderData: keepPreviousData,
    refetchInterval: query => query.state.data?.last_mail?.mail?.pending ? MAIL_POLL_MS : false,
  });
  return <>
    <Link className="admin-back" to={ADMIN_USERS}>{t("admin.allUsers")}</Link>
    {result.isError ? <AdminError error={result.error} retry={() => void result.refetch()} />
      : result.data ? <Card api={api} role={role} user={result.data}
        period={period} loadingActivity={result.isPlaceholderData} />
      : <p role="status">{t("loading")}</p>}
  </>;
}

function Card({ api, role, user, period, loadingActivity }: {
  api: AdminAPI; role: AdminRole; user: UserCard; period: ActivityPeriod; loadingActivity: boolean;
}) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const { changed, checkAccess } = useAdminChanges();
  const [error, setError] = useState<unknown>(null);
  const [quotaBusy, setQuotaBusy] = useState(false);
  const [action, setAction] = useState<{
    kind: ProtectedAction;
    target: UserCard;
    opener: HTMLButtonElement;
  } | null>(null);
  const [composing, setComposing] = useState(false);
  const [sent, setSent] = useState<JournalEntry | null>(null);
  const writeMail = useRef<HTMLButtonElement>(null);
  const lastMail = sent && (!user.last_mail || sent.occurred_at > user.last_mail.occurred_at)
    ? sent : user.last_mail;

  function closeAction() {
    const opener = action?.opener;
    setAction(null);
    if (opener) requestAnimationFrame(() => {
      if (opener.isConnected) opener.focus();
    });
  }

  function cancelCompose() {
    setComposing(false);
    requestAnimationFrame(() => writeMail.current?.focus());
  }

  async function quota() {
    setQuotaBusy(true);
    setError(null);
    try {
      await api.quota(user.id, { email: user.email, enabled: !user.report_quota_exempt });
      changed();
    } catch (failure) {
      setError(failure);
      checkAccess(failure);
    } finally {
      setQuotaBusy(false);
    }
  }

  return <>
    <header className="admin-card-overview">
      <div className="admin-card-heading">
        <h3>{user.email}</h3>
        <span className="admin-badge">{t(user.email_verified ? "admin.confirmed" : "admin.unconfirmed")}</span>
      </div>
      <UserStats user={user} />
    </header>
    <section className="admin-activity" aria-labelledby="admin-user-activity">
      <h4 id="admin-user-activity">{t("admin.activitySummary", { days: period })}</h4>
      {loadingActivity ? <p role="status">{t("loading")}</p> : <dl className="admin-user-stats">
        {Object.entries(activityMetrics).map(([metric, label]) => <div key={metric}>
          <dt>{t(`admin.${label}`)}</dt>
          <dd>{user[metric as keyof typeof activityMetrics].toLocaleString(i18n.language)}</dd>
        </div>)}
      </dl>}
    </section>
    <section className="admin-section" aria-labelledby="admin-account-management">
      <h4 id="admin-account-management">{t("admin.accountManagement")}</h4>
      <dl className="admin-ids admin-account-meta">
        <div><dt>{t("admin.role")}</dt><dd>{t(`admin.roles.${user.role}`)}</dd></div>
        <div><dt>{t("admin.pdfQuota")}</dt><dd>{t(user.report_quota_exempt ? "admin.yes" : "admin.no")}</dd></div>
        <AccountId value={user.id} />
      </dl>
      <div className="admin-actions">
        <button type="button" disabled={quotaBusy} onClick={() => void quota()}>
          {t(user.report_quota_exempt ? "admin.revokeQuota" : "admin.grantQuota")}
        </button>
        {role === "owner" && user.role !== "owner" && <button type="button"
          onClick={event => setAction({
            kind: user.role === "admin" ? "revokeAdmin" : "grantAdmin",
            target: user,
            opener: event.currentTarget,
          })}>
          {t(user.role === "admin" ? "admin.revokeAdmin" : "admin.grantAdmin")}
        </button>}
        {user.role === "user" && <button className="admin-danger" type="button"
          onClick={event => setAction({ kind: "delete", target: user, opener: event.currentTarget })}>{t("admin.delete")}</button>}
      </div>
      {error !== null && <AdminError error={error} />}
    </section>
    <section className="admin-section" aria-labelledby="admin-single">
      <h3 id="admin-single">{t("admin.singleMail")}</h3>
      {lastMail && <div className="admin-result">
        <h4>{t("admin.singleResult")}</h4><MailStatus entry={lastMail} />
      </div>}
      {composing ? <MailComposer api={api} target={user.id}
        cancel={cancelCompose} onSent={entry => { setSent(entry); setComposing(false); }} />
        : <button ref={writeMail} className="primary" type="button" onClick={() => setComposing(true)}>
          {t("admin.singleNew")}
        </button>}
    </section>
    {action && <ConfirmAccount api={api} action={action.kind} user={action.target} close={closeAction}
      done={() => {
        changed();
        if (action.kind === "delete") {
          setAction(null);
          navigate(ADMIN_USERS, { state: { accountDeleted: true } });
        } else closeAction();
      }} />}
  </>;
}

function AccountId({ value }: { value: string }) {
  const { t } = useTranslation();
  const [feedback, setFeedback] = useState<{ message: "idCopied" | "idCopyFailed" } | null>(null);

  useEffect(() => {
    if (feedback?.message !== "idCopied") return;
    const timeout = window.setTimeout(() => setFeedback(null), COPY_FEEDBACK_MS);
    return () => window.clearTimeout(timeout);
  }, [feedback]);

  async function copy() {
    setFeedback(null);
    try {
      await navigator.clipboard.writeText(value);
      setFeedback({ message: "idCopied" });
    } catch {
      setFeedback({ message: "idCopyFailed" });
    }
  }

  return <div className="admin-account-id">
    <dt>ID</dt>
    <dd>
      <div className="admin-account-id-value">
        <code>{value}</code>
        <span className="admin-copy-control">
          <button className="admin-copy-id" type="button" aria-label={t("admin.copyId")}
            title={t("admin.copyId")} onClick={() => void copy()} />
          <span className="admin-copy-feedback" role="status">
            {feedback?.message === "idCopied" && t("admin.idCopied")}
          </span>
        </span>
      </div>
      {feedback?.message === "idCopyFailed" &&
        <span className="admin-copy-error" role="alert">{t("admin.idCopyFailed")}</span>}
    </dd>
  </div>;
}

function ConfirmAccount({ api, action, user, close, done }: {
  api: AdminAPI; action: ProtectedAction; user: UserCard; close: () => void; done: () => void;
}) {
  const { t } = useTranslation();
  const { checkAccess } = useAdminChanges();
  const [password, setPassword] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const deleting = action === "delete";

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || (deleting && !confirmed)) return;
    setBusy(true);
    setError(null);
    try {
      const data = { email: user.email, current_password: password };
      if (deleting) await api.delete(user.id, { ...data, confirmed: true });
      else await api.role(user.id, { ...data, role: action === "grantAdmin" ? "admin" : "user" });
      done();
    } catch (failure) {
      setError(failure);
      setPassword("");
      checkAccess(failure);
    } finally {
      setBusy(false);
    }
  }

  return <Modal title={t(`admin.${action}`)} suspended={false} disabled={busy} close={close}>
    <p className="admin-confirm-target"><strong>{user.email}</strong><br /><code>{user.id}</code></p>
    <p>{t(deleting ? "admin.deleteHelp" : action === "grantAdmin" ? "admin.roleGrantHelp" : "admin.roleRevokeHelp")}</p>
    <form onSubmit={submit}>
      <fieldset disabled={busy}>
        <label>{t("admin.password")}
          <input type="password" autoComplete="current-password" value={password}
            onChange={event => setPassword(event.target.value)} required />
        </label>
        {deleting && <label className="admin-checkbox">
          <input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
          {t("admin.deleteConfirm")}
        </label>}
        <div className="admin-actions">
          <button type="submit" className={deleting ? "admin-danger-solid" : "primary"}
            disabled={!password || (deleting && !confirmed)}>{t(`admin.${action}`)}</button>
          <button type="button" onClick={close}>{t("cancel")}</button>
        </div>
      </fieldset>
    </form>
    {busy && <p role="status">{t("saving")}</p>}
    {error !== null && <AdminError error={error} />}
  </Modal>;
}
