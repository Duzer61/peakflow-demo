import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import type { AdminAPI, JournalEntry } from "../api/admin";
import { AdminError, DateTime, errorCode, MAIL_POLL_MS, Pager } from "./common";
import { MailComposer } from "./MailComposer";
import { MailStatus } from "./MailStatus";

const overviewMetrics = ["total", "registrations", "logins", "captcha_successful"] as const;

export function Overview({ api, identity, accountEmail }: {
  api: AdminAPI; identity: string; accountEmail: string;
}) {
  const { t, i18n } = useTranslation();
  const data = useQuery({
    queryKey: ["admin", identity, "overview"],
    queryFn: api.overview,
    refetchInterval: query => query.state.data?.broadcast?.mail?.pending ? MAIL_POLL_MS : false,
  });
  if (data.isError) return <AdminError error={data.error} retry={() => void data.refetch()} />;
  if (!data.data) return <p role="status">{t("loading")}</p>;
  return <>
    <dl className="admin-metrics">
      {overviewMetrics.map(metric => <div key={metric}>
        <dt>{t(`admin.${metric}`)}</dt><dd>{data.data[metric].toLocaleString(i18n.language)}</dd>
      </div>)}
    </dl>
    {data.data.tracking_started_at && <p className="muted admin-tracking">
      {t("admin.tracking", { date: new Intl.DateTimeFormat(
        i18n.language, { dateStyle: "long" },
      ).format(new Date(data.data.tracking_started_at)) })}
    </p>}
    <Broadcast api={api} identity={identity} accountEmail={accountEmail} latest={data.data.broadcast} />
    <Journal api={api} identity={identity} />
  </>;
}

function Broadcast({ api, identity, accountEmail, latest }: {
  api: AdminAPI; identity: string; accountEmail: string; latest: JournalEntry | null;
}) {
  const { t } = useTranslation();
  const storageKey = `peakflow.admin.broadcast.${identity}`;
  const [composing, setComposing] = useState(false);
  const [tracked, setTracked] = useState(() => sessionStorage.getItem(storageKey));
  const [submitted, setSubmitted] = useState<JournalEntry | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const prepare = useRef<HTMLButtonElement>(null);
  const found = useQuery({
    queryKey: ["admin", identity, "mail", tracked],
    queryFn: () => api.mail(tracked!),
    enabled: !!tracked && tracked !== latest?.id && !composing,
    refetchInterval: query => query.state.data?.mail?.pending ? MAIL_POLL_MS : false,
  });
  // Для одной операции обзор продолжает обновляться после отключения отдельного запроса.
  const result = latest?.id === tracked ? latest : found.data ?? submitted;
  const busy = !!(latest?.mail?.pending || result?.mail?.pending);

  function cancelCompose() {
    setComposing(false);
    requestAnimationFrame(() => {
      const button = prepare.current;
      if (button?.disabled) heading.current?.focus();
      else button?.focus();
    });
  }

  function remember(id: string | null) {
    if (id) sessionStorage.setItem(storageKey, id);
    else sessionStorage.removeItem(storageKey);
    setTracked(id);
  }

  return <section className="admin-section" aria-labelledby="admin-broadcast">
    <h3 ref={heading} tabIndex={-1} id="admin-broadcast">{t("admin.broadcast")}</h3>
    <p className="muted">{t("admin.broadcastHelp")}</p>
    {latest && <div className="admin-result"><h4>{t("admin.broadcastResult")}</h4>
      <MailStatus entry={latest} />
    </div>}
    {result && result.id !== latest?.id && <div className="admin-result">
      <h4>{t("admin.broadcastResult")}</h4><MailStatus entry={result} />
    </div>}
    {tracked && !composing && !result && found.isError && (
      errorCode(found.error) === "resource_not_found"
        ? <div><p role="status">{t("admin.lookupMissing")}</p>
          <button type="button" onClick={() => void found.refetch()}>{t("checkResult")}</button></div>
        : <AdminError error={found.error} retry={() => void found.refetch()} />
    )}
    {busy && <p className="muted">{t("admin.broadcastBusy")}</p>}
    {composing ? <MailComposer api={api} target={null} accountEmail={accountEmail} remember={remember}
      cancel={cancelCompose} onSent={entry => {
        setSubmitted(entry);
        setComposing(false);
        heading.current?.focus();
      }} /> : <button ref={prepare} className="primary" type="button" disabled={busy}
      onClick={() => setComposing(true)}>{t("admin.broadcastNew")}</button>}
  </section>;
}

function Journal({ api, identity }: { api: AdminAPI; identity: string }) {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const history = useQuery({
    queryKey: ["admin", identity, "journal", page],
    queryFn: () => api.journal(page),
    refetchInterval: query =>
      query.state.data?.entries.some(entry => entry.mail?.pending) ? MAIL_POLL_MS : false,
  });
  return <section className="admin-section" aria-labelledby="admin-journal">
    <h3 id="admin-journal">{t("admin.journal")}</h3>
    <p className="muted">{t("admin.journalHelp")}</p>
    {history.isError ? <AdminError error={history.error} retry={() => void history.refetch()} />
      : !history.data ? <p role="status">{t("loading")}</p>
      : <>
        {!history.data.entries.length && <p>{t("admin.journalEmpty")}</p>}
        <ol className="admin-journal">
          {history.data.entries.map(entry => <JournalRow key={entry.id} entry={entry} />)}
        </ol>
        <Pager page={page} hasNext={history.data.has_next} change={setPage} />
      </>}
  </section>;
}

function JournalRow({ entry }: { entry: JournalEntry }) {
  const { t } = useTranslation();
  return <li>
    <div className="admin-journal-heading">
      <strong>{t(`admin.kinds.${entry.kind}`)}</strong>
      <span className="muted"><DateTime value={entry.occurred_at} /> · {
        t(entry.source === "terminal" ? "admin.terminalSource" : "admin.adminSource")
      }</span>
    </div>
    <dl className="admin-ids">
      {entry.actor_id && <div><dt>{t("admin.actor")}</dt><dd><code>{entry.actor_id}</code></dd></div>}
      {entry.target_id && <div><dt>{t("admin.target")}</dt><dd><code>{entry.target_id}</code></dd></div>}
      {entry.mail && <div><dt>{t("admin.operation")}</dt><dd><code>{entry.id}</code></dd></div>}
    </dl>
    {entry.old_role && entry.new_role && <p>
      {t(`admin.roles.${entry.old_role}`)} → {t(`admin.roles.${entry.new_role}`)}
    </p>}
    {entry.pdf_exempt !== null && <p>{t(entry.pdf_exempt ? "admin.grantQuota" : "admin.revokeQuota")}</p>}
    {entry.mail ? <MailStatus entry={entry} details={false} /> : <p className="muted">{t("admin.applied")}</p>}
  </li>;
}
