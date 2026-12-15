import { useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import type { AdminAPI, JournalEntry, MailPreview } from "../api/admin";
import { ApiError } from "../api/auth";
import constraints from "../api/constraints.json";
import { AdminError, FocusHeading, useAdminChanges } from "./common";

const { subjectMax, bodyMax, broadcastPhrase } = constraints.admin;

function ambiguous(error: unknown) {
  return !(error instanceof ApiError)
    || ["internal_error", "storage_unavailable", "operation_in_progress"].includes(error.code);
}

export function MailComposer({ api, target, accountEmail, cancel, onSent, remember }: {
  api: AdminAPI; cancel: () => void; onSent: (entry: JournalEntry) => void;
  remember?: (identity: string | null) => void;
} & ({ target: null; accountEmail: string } | { target: string; accountEmail?: never })) {
  const { t } = useTranslation();
  const { changed, checkAccess } = useAdminChanges();
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [preview, setPreview] = useState<MailPreview | null>(null);
  const [phrase, setPhrase] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState("");
  const [uncertain, setUncertain] = useState(false);
  const running = useRef(false);
  const draft = { subject, body, target_id: target };
  const broadcast = target === null;
  const overLimit = Array.from(subject).length > subjectMax || Array.from(body).length > bodyMax;

  function accept(entry: JournalEntry) {
    setUncertain(false);
    changed();
    onSent(entry);
  }

  async function run(action: () => Promise<void>) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (failure) {
      setError(failure);
      checkAccess(failure);
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  function prepare(event: FormEvent) {
    event.preventDefault();
    if (overLimit) return;
    void run(async () => {
      setPreview(await api.preview(draft));
      setMessage("");
    });
  }

  function send(event: FormEvent) {
    event.preventDefault();
    if (!preview || preview.count === 0) return;
    void run(async () => {
      remember?.(preview.operation_id);
      try {
        const result = await api.confirm({
          ...draft, token: preview.token, phrase: broadcast ? phrase : null,
          current_password: broadcast ? password : null,
        });
        if (result.operation) accept(result.operation);
        else if (result.preview) {
          remember?.(null);
          setPreview(result.preview);
          setPhrase("");
          setPassword("");
          setUncertain(false);
          setMessage("previewChanged");
        }
      } catch (failure) {
        if (ambiguous(failure)) setUncertain(true);
        else {
          // После потери ответа первоначальный запрос ещё мог завершиться.
          if (!uncertain) remember?.(null);
          if (failure instanceof ApiError && failure.code === "admin_broadcast_busy") changed();
          throw failure;
        }
      }
    });
  }

  function lookup() {
    if (!preview) return;
    void run(async () => {
      try {
        accept(await api.mail(preview.operation_id));
      } catch (failure) {
        if (failure instanceof ApiError && failure.code === "resource_not_found") {
          setMessage("lookupMissing");
        } else throw failure;
      }
    });
  }

  function edit() {
    setPreview(null);
    setError(null);
    setMessage("");
    setPhrase("");
    setPassword("");
  }

  return <div className="admin-composer">
    {preview ? <>
      <FocusHeading key={preview.operation_id}>{t("admin.preview")}</FocusHeading>
      <dl className="admin-preview">
        <div><dt>{t(broadcast ? "admin.recipients" : "admin.recipient")}</dt>
          <dd>{broadcast ? preview.count : preview.email ?? t("admin.noData")}</dd></div>
        <div><dt>{t("admin.subject")}</dt><dd>{preview.subject}</dd></div>
        <div><dt>{t("admin.body")}</dt><dd className="admin-message-body">{preview.body}</dd></div>
      </dl>
      {preview.count === 0 && <p role="status">{t("admin.noRecipients")}</p>}
      <form onSubmit={send}>
        <fieldset disabled={busy}>
          {broadcast && preview.count > 0 && <>
            <label>{t("admin.phrase", { phrase: broadcastPhrase })}
              <input autoComplete="off" value={phrase} onChange={event => setPhrase(event.target.value)} required />
            </label>
            {/* Менеджер паролей получает логин отдельно от фразы подтверждения. */}
            <input type="text" name="username" autoComplete="username" hidden
              defaultValue={accountEmail} />
            <label>{t("admin.password")}
              <input type="password" autoComplete="current-password" value={password}
                onChange={event => setPassword(event.target.value)} required />
            </label>
          </>}
          <div className="admin-actions">
            <button className="primary" type="submit"
              disabled={!preview.count || (broadcast && (phrase !== broadcastPhrase || !password))}>
              {broadcast ? t("admin.sendAll", { count: preview.count }) : t("admin.send")}
            </button>
            <button type="button" onClick={uncertain ? lookup : edit}>
              {t(uncertain ? "checkResult" : "admin.edit")}
            </button>
            <button type="button" onClick={cancel}>{t("cancel")}</button>
          </div>
        </fieldset>
      </form>
    </> : <form onSubmit={prepare}>
      <fieldset disabled={busy}>
        <label>{t("admin.subject")}
          <input value={subject} onChange={event => setSubject(event.target.value)}
            required autoFocus />
        </label>
        <label>{t("admin.body")}
          <textarea value={body} onChange={event => setBody(event.target.value)}
            required rows={6} />
        </label>
        {overLimit && <p className="error" role="status">
          {t("admin.mailLength", { subjectMax, bodyMax })}
        </p>}
        <div className="admin-actions">
          <button className="primary" type="submit" disabled={overLimit}>{t("admin.preview")}</button>
          <button type="button" onClick={cancel}>{t("cancel")}</button>
        </div>
      </fieldset>
    </form>}
    {busy && <p role="status">{t("saving")}</p>}
    {uncertain && <p role="status">{t("admin.mailUnconfirmed")}</p>}
    {message && <p role="status">{t(`admin.${message}`)}</p>}
    {error !== null && <AdminError error={error} />}
  </div>;
}
