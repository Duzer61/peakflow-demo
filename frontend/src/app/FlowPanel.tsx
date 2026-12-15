import { useState } from "react";
import { useTranslation } from "react-i18next";
import i18n from "../locales";
import type { Flow } from "../api/auth";
import { FieldsForm, newEmailField, passwordFields, type EmailFieldError } from "./forms";

type Recipient = "primary" | "old" | "new";
type Result = Promise<boolean | undefined>;
type Actions = {
  verify: (recipient: Recipient, code: string) => Result;
  resend: (recipient: Recipient) => Result;
  address: (email: string) => Result;
  complete: (password: string) => Result;
  cancel: () => Result;
  restart: () => void;
};

export function FlowPanel({
  flow,
  disabled,
  clock,
  actions,
  emailError,
}: {
  flow: Flow;
  disabled: boolean;
  clock: number;
  actions: Actions;
  emailError?: EmailFieldError | undefined;
}) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  if (flow.step === "expired" || flow.step === "cancelled")
    return (
      <>
        <p>{t("expired")}</p>
        <button onClick={actions.restart}>{t("startAgain")}</button>
      </>
    );
  if (flow.step === "new_password")
    return (
      <>
        <FieldsForm
          fields={passwordFields}
          submit="save"
          disabled={disabled}
          onSubmit={(v) => actions.complete(v.next)}
        />
        <button
          className="text-button"
          disabled={disabled}
          onClick={() => void actions.cancel()}
        >
          {t("cancel")}
        </button>
      </>
    );
  return (
    <>
      <p>{t("codeSent")}</p>
      <p className="email-address">{flow.email}</p>
      {flow.new_email && (
        <p className="email-address">
          {t("newEmail")}: {flow.new_email}
        </p>
      )}
      <p className="muted">
        {t("flowExpires")}:{" "}
        {new Date(flow.expires_at).toLocaleTimeString(i18n.language)}
      </p>
      {(flow.purpose === "email_change"
        ? (["old", "new"] as const)
        : (["primary"] as const)
      ).map((recipient) => {
        const confirmed =
          recipient === "old"
            ? flow.old_confirmed
            : recipient === "new"
              ? flow.new_confirmed
              : false;
        const timing = flow.codes[recipient];
        return (
          <section className="code-section" key={recipient}>
            {flow.purpose === "email_change" && (
              <h3>
                {t(
                  confirmed
                    ? recipient === "old"
                      ? "oldConfirmed"
                      : "newConfirmed"
                    : recipient === "old"
                      ? "oldCode"
                      : "newCode",
                )}
              </h3>
            )}
            {!confirmed && (
              <>
                <FieldsForm
                  key={`${flow.id}-${recipient}-${timing?.expires_at}`}
                  fields={[
                    {
                      name: "code",
                      label:
                        recipient === "primary"
                          ? "code"
                          : recipient === "old"
                            ? "oldCode"
                            : "newCode",
                      help: "codeHelp",
                      autoComplete: "one-time-code",
                    },
                  ]}
                  submit="verify"
                  disabled={disabled}
                  onSubmit={(v) => actions.verify(recipient, v.code)}
                />
                {timing && (
                  <p className="muted">
                    {t("codeExpires")}:{" "}
                    {timing &&
                      new Date(timing.expires_at).toLocaleTimeString(
                        i18n.language,
                      )}
                    <br />
                    {t("resendAt")}:{" "}
                    {new Date(timing.resend_at).toLocaleTimeString(
                      i18n.language,
                    )}
                  </p>
                )}
                <button
                  className="text-button"
                  disabled={
                    disabled ||
                    (!!timing && clock < new Date(timing.resend_at).getTime())
                  }
                  onClick={() => void actions.resend(recipient)}
                >
                  {t("resend")}
                </button>
              </>
            )}
          </section>
        );
      })}
      {flow.purpose === "registration" && (
        <>
          <button
            className="text-button"
            disabled={disabled}
            onClick={() => setEditing(!editing)}
          >
            {t("changeAddress")}
          </button>
          {editing && (
            <FieldsForm
              fields={[newEmailField]}
              emailError={emailError}
              submit="saveAddress"
              disabled={disabled}
              defaults={{ email: flow.email || "" }}
              onSubmit={async (v) => {
                const result = await actions.address(v.email);
                if (result) setEditing(false);
                return result;
              }}
            />
          )}
        </>
      )}
      <button
        className="text-button"
        disabled={disabled}
        onClick={() => void actions.cancel()}
      >
        {t("cancel")}
      </button>
    </>
  );
}
