import { useState } from "react";
import { useTranslation } from "react-i18next";
import type { Session } from "../api/auth";
import { LegalLinks } from "./LegalLinks";
import {
  FieldsForm,
  emailField,
  newEmailField,
  loginFields,
  currentField,
  passwordFields,
  type Field,
  type EmailFieldError,
  type Values,
  type Confirmation,
} from "./forms";

const registrationConfirmations = [
  {
    name: "termsAccepted",
    label: "acceptTerms",
    requiredError: "acceptTermsRequired",
    links: <LegalLinks documents={["terms", "privacy"]} />,
  },
  {
    name: "dataConsentGiven",
    label: "giveDataConsent",
    requiredError: "giveDataConsentRequired",
    links: <LegalLinks documents={["consent"]} />,
  },
] satisfies readonly Confirmation[];

export type FormMode =
  | "login"
  | "registration"
  | "recovery"
  | "profile"
  | "password"
  | "email"
  | "delete";

export function AccountForm({
  mode,
  profile,
  disabled,
  onSubmit,
  choose,
  emailError,
}: {
  mode: FormMode;
  profile: Session["profile"];
  disabled: boolean;
  onSubmit: (v: Values) => Promise<boolean | undefined>;
  choose: (mode: FormMode | "welcome") => void;
  emailError?: EmailFieldError | undefined;
}) {
  const { t } = useTranslation();
  const [confirmed, setConfirmed] = useState(false);
  const name: Field = {
    name: "name",
    label: "name",
    help: "nameHelp",
    optional: true,
    autoComplete: "nickname",
  };
  const fields: Record<FormMode, Field[]> = {
    delete: [currentField],
    login: loginFields,
    registration: [
      newEmailField,
      {
        name: "password",
        label: "password",
        type: "password",
        autoComplete: "new-password",
        help: "passwordHelp",
      },
      { name: "confirm", label: "confirmPassword", type: "password", autoComplete: "new-password", matches: "password" },
      name,
    ],
    recovery: [emailField],
    profile: [name],
    password: [currentField, ...passwordFields],
    email: [{ ...newEmailField, label: "newEmail" }, currentField],
  };
  const submit: Record<FormMode, string> = {
    delete: "deleteAccount",
    login: "login",
    registration: "registration",
    recovery: "send",
    profile: "save",
    password: "save",
    email: "send",
  };
  return (
    <>
      {mode === "profile" && <p className="email-address">{profile?.email}</p>}
      {mode === "delete" && <><p>{t("deleteAccountHelp")}</p><label className="account-delete-confirm"><input type="checkbox" checked={confirmed} disabled={disabled} onChange={event=>setConfirmed(event.target.checked)}/>{t("deleteAccountConfirm")}</label></>}
      <FieldsForm
        key={mode}
        fields={fields[mode]}
        defaults={mode === "profile" ? { name: profile?.name || "" } : {}}
        submit={submit[mode]}
        disabled={disabled || (mode === "delete" && !confirmed)}
        onSubmit={onSubmit}
        emailError={emailError}
        confirmations={mode === "registration" ? registrationConfirmations : []}
      />
      {mode === "profile" && <LegalLinks />}
      {mode === "login" && (
        <button
          className="text-button"
          disabled={disabled}
          onClick={() => choose("recovery")}
        >
          {t("forgot")}
        </button>
      )}
      {mode !== "profile" && (
        <button
          className="text-button"
          disabled={disabled}
          onClick={() =>
            choose(
              mode === "password" || mode === "email" || mode === "delete" ? "profile" : "welcome",
            )
          }
        >
          {t("back")}
        </button>
      )}
    </>
  );
}
