import { useEffect, useId, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import constraints from "../api/constraints.json";

type TextValues = {
  email: string;
  password: string;
  current: string;
  next: string;
  confirm: string;
  name: string;
  code: string;
};
export type Field = {
  name: keyof TextValues;
  label: string;
  type?: string;
  help?: string;
  optional?: boolean;
  autoComplete?: string;
  matches?: keyof TextValues;
  requiresAsciiLocalPart?: boolean;
};
export type EmailFieldError = "errors.email_invalid" | "errors.email_local_part_unsupported";
const newEmailLocalPartPattern = new RegExp(constraints.newEmail.localPartPattern);
type ConfirmationName = "termsAccepted" | "dataConsentGiven";
export type Values = TextValues & Record<ConfirmationName, boolean>;
export type Confirmation = {
  name: ConfirmationName;
  label: string;
  requiredError: string;
  links: ReactNode;
};
const initial: Values = {
  termsAccepted: false,
  dataConsentGiven: false,
  email: "",
  password: "",
  current: "",
  next: "",
  confirm: "",
  name: "",
  code: "",
};

export function FieldsForm({
  fields,
  submit,
  onSubmit,
  disabled = false,
  defaults = {},
  children,
  emailError,
  confirmations = [],
}: {
  fields: Field[];
  submit: string;
  onSubmit: (values: Values) => Promise<boolean | void>;
  disabled?: boolean;
  defaults?: Partial<Values>;
  children?: ReactNode;
  emailError?: EmailFieldError | undefined;
  confirmations?: readonly Confirmation[];
}) {
  const { t } = useTranslation();
  const scope = useId();
  const {
    register,
    handleSubmit,
    getValues,
    reset,
    setError,
    clearErrors,
    formState: { errors, isSubmitting, isDirty },
  } = useForm<Values>({
    defaultValues: { ...initial, ...defaults },
  });
  useEffect(() => {
    if (emailError) setError("email", { type: "server", message: emailError }, { shouldFocus: true });
    else clearErrors("email");
  }, [emailError, setError, clearErrors]);
  useEffect(() => {
    const leave = (event: BeforeUnloadEvent) => {
      if (isDirty) event.preventDefault();
    };
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, [isDirty]);
  return (
    <form
      data-dirty={isDirty}
      onSubmit={handleSubmit(async (values) => {
        if (await onSubmit(values)) reset(values);
      })}
      noValidate
    >
      <fieldset disabled={disabled || isSubmitting}>
        {fields.map((field) => (
          <div className="field" key={field.name}>
            <label htmlFor={`${scope}-${field.name}`}>{t(field.label)}</label>
            <input
              id={`${scope}-${field.name}`}
              type={field.type || "text"}
              autoComplete={field.autoComplete || "off"}
              inputMode={
                field.name === "code"
                  ? "numeric"
                  : field.type === "email"
                    ? "email"
                    : "text"
              }
              aria-invalid={!!errors[field.name]}
              aria-describedby={`${scope}-${field.name}-hint ${scope}-${field.name}-error`}
              {...register(field.name, {
                required: field.optional ? false : "required",
                setValueAs: (value: string) => field.type === "email" ? value.trim() : value,
                validate: (value) => {
                  if (field.type === "password" && field.name !== "confirm") {
                    const { minCodePoints, maxCodePoints, shortMaxCodePoints, shortMinDistinctCodePoints } =
                      constraints.password;
                    const length = [...value].length;
                    if (length < minCodePoints || length > maxCodePoints)
                      return "passwordLength";
                    if (
                      field.autoComplete === "new-password" &&
                      length <= shortMaxCodePoints &&
                      new Set(value).size < shortMinDistinctCodePoints
                    )
                      return "errors.password_distinct_characters";
                  }
                  if (field.matches && value !== getValues(field.matches))
                    return "mismatch";
                  if (
                    field.name === "code" &&
                    !new RegExp(constraints.code.pattern).test(value)
                  )
                    return "codeInvalid";
                  if (
                    field.name === "name" &&
                    [...value].length > constraints.name.maxCodePoints
                  )
                    return "errors.validation_failed";
                  if (field.type === "email") {
                    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value))
                      return "errors.email_invalid";
                    if (
                      field.requiresAsciiLocalPart &&
                      !newEmailLocalPartPattern.test(value.slice(0, value.indexOf("@")))
                    )
                      return "errors.email_local_part_unsupported";
                  }
                  return true;
                },
              })}
            />
            <small id={`${scope}-${field.name}-hint`}>
              {field.help ? t(field.help) : ""}
            </small>
            <small className="field-error" role={errors[field.name] ? "alert" : undefined} id={`${scope}-${field.name}-error`}>
              {errors[field.name]?.message
                ? t(errors[field.name]?.message || "")
                : ""}
            </small>
          </div>
        ))}
        {confirmations.map(({ name, label, requiredError, links }) => (
          <div className="field form-confirmation" key={name}>
            <label className="form-confirmation-label">
              <input
                type="checkbox"
                required
                aria-invalid={!!errors[name]}
                aria-describedby={errors[name] ? `${scope}-${name}-error` : undefined}
                {...register(name, { required: requiredError })}
              />
              <span>{t(label)}</span>
            </label>
            {links}
            {errors[name]?.message && (
              <small className="field-error" role="alert" id={`${scope}-${name}-error`}>
                {t(errors[name].message)}
              </small>
            )}
          </div>
        ))}
        {children}
        <button className="primary" type="submit">
          {t(isSubmitting ? "saving" : submit)}
        </button>
      </fieldset>
    </form>
  );
}

export const passwordFields: Field[] = [
  {
    name: "next",
    label: "newPassword",
    type: "password",
    autoComplete: "new-password",
    help: "passwordHelp",
  },
  {
    name: "confirm",
    matches: "next",
    label: "confirmPassword",
    type: "password",
    autoComplete: "new-password",
  },
];
export const emailField: Field = {
  name: "email",
  label: "email",
  type: "email",
  autoComplete: "email",
};
export const newEmailField: Field = { ...emailField, requiresAsciiLocalPart: true };
export const loginFields: Field[] = [
  emailField,
  {
    name: "password",
    label: "password",
    type: "password",
    autoComplete: "current-password",
  },
];
export const currentField: Field = {
  name: "current",
  label: "currentPassword",
  type: "password",
  autoComplete: "current-password",
};
