import { useTranslation } from "react-i18next";
import type { JournalEntry, MailCounts } from "../api/admin";
import { DateTime } from "./common";

const states = ["pending", "accepted", "failed", "unknown", "skipped"] as const;

export function MailStatus({ entry, details = true }: { entry: JournalEntry; details?: boolean }) {
  const { t } = useTranslation();
  const mail = entry.mail;
  if (!mail) return null;
  return <div className="admin-mail-status">
    {mail.total === 1 && entry.kind !== "broadcast"
      ? <p className="admin-status-label" role="status">{t(`admin.${singleState(mail)}`)}</p>
      : <dl className="admin-counts">
        <div><dt>{t("admin.recipients")}</dt><dd>{mail.total}</dd></div>
        {states.map(state => <div key={state}><dt>{t(`admin.${state}`)}</dt><dd>{mail[state]}</dd></div>)}
      </dl>}
    {details && <>
      <p className="muted admin-operation">
        <DateTime value={entry.occurred_at} /> · {t("admin.operation")} <code>{entry.id}</code>
      </p>
      {mail.accepted > 0 && <p className="muted">{t("admin.acceptedHelp")}</p>}
      {mail.unknown > 0 && <p className="muted">{t("admin.unknownHelp")}</p>}
    </>}
  </div>;
}

function singleState(mail: MailCounts) {
  return states.find(state => mail[state] > 0) ?? "pending";
}
