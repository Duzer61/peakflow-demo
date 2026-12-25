import { useEffect, useId, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import type { components } from "../api/schema";
import constraints from "../api/constraints.json";
export type MeasurementInput = components["schemas"]["MeasurementInput"];
export type Measurement = components["schemas"]["Measurement"];
type Draft = {
  pef: string;
  date: string;
  period: "am" | "pm";
  comment: string;
  symptoms: MeasurementInput["symptoms"];
};

const commentLimit = constraints.comment.maxCodePoints;

function commentLength(value: string) {
  // Контракт считает кодовые точки, поэтому эмодзи может занимать одну позицию.
  return Array.from(value).length;
}

export function MeasurementForm({ initial, disabled, submit, close, children, locked = false }: {
  initial: MeasurementInput;
  disabled: boolean;
  locked?: boolean;
  submit: (value: MeasurementInput) => Promise<unknown>;
  close: () => void;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  const id = useId();
  const { register, watch, handleSubmit, formState: { errors, isDirty, isSubmitting } } = useForm<Draft>({
    defaultValues: { date: initial.date, period: initial.period, pef: String(initial.pef || ""), comment: initial.comment, symptoms: initial.symptoms },
  });
  const commentId = `${id}-comment`;
  const counterId = `${commentId}-count`;
  const errorId = `${commentId}-error`;
  const used = commentLength(watch("comment"));
  useEffect(() => {
    const leave = (event: BeforeUnloadEvent) => { if (isDirty)
      event.preventDefault(); };
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, [isDirty]);
  return <form noValidate data-dirty={isDirty} onSubmit={handleSubmit(v => submit({ date: v.date, period: v.period, pef: Number(v.pef), comment: v.comment, symptoms: v.symptoms, timezone: initial.timezone }))}>
  <fieldset disabled={disabled || isSubmitting || locked}>
   <div className="field pef-field"><label htmlFor={`${id}-pef`}>{t("d.pef")}</label>
    <input id={`${id}-pef`} autoFocus inputMode="numeric" autoComplete="off" aria-invalid={!!errors.pef} {...register("pef", { validate: value => /^\d+$/.test(value) && Number(value) >= constraints.pef.min && Number(value) <= constraints.pef.max || "d.integer" })}/>
    {errors.pef && <p role="alert" className="error">{t(String(errors.pef.message))}</p>}</div>
   <div className="diary-two"><div className="field"><label htmlFor={`${id}-date`}>{t("d.date")}</label>
    <input id={`${id}-date`} type="date" min={constraints.measurementDate.min} {...register("date", { required: "required", validate: value => value >= constraints.measurementDate.min || "d.invalid" })}/>
    {errors.date && <p role="alert">{t(String(errors.date.message || "required"))}</p>}</div>
   <div className="field"><label htmlFor={`${id}-period`}>{t("d.period")}</label>
    <select id={`${id}-period`} {...register("period")}><option value="am">{t("d.am")}</option><option value="pm">{t("d.pm")}</option></select></div></div>
   <details open={!!initial.comment || Object.values(initial.symptoms).some(Boolean)}>
    <summary>{t("d.details")}</summary>
    <div className="symptoms">{(["cough", "breathlessness", "wheezing", "chest_tightness"] as const).map(key => <label key={key}><input type="checkbox" {...register(`symptoms.${key}`)}/>{t(`d.${key}`)}</label>)}</div>
    <div className="field">
     <label htmlFor={commentId}>{t("d.comment")}</label>
     <textarea id={commentId} rows={4} aria-invalid={!!errors.comment}
       aria-describedby={errors.comment ? `${counterId} ${errorId}` : counterId}
       {...register("comment", { validate: value => commentLength(value) <= commentLimit })}/>
     <span id={counterId}
       className={used > commentLimit ? "comment-count field-error" : "comment-count muted"}>
       {t("d.commentCount", { used, limit: commentLimit })}
     </span>
     {errors.comment && <p id={errorId} role="alert" className="error">{t("d.tooLong", { limit: commentLimit })}</p>}
    </div>
   </details>
  </fieldset>
  {children}
  <div className="actions"><button className="primary" disabled={disabled || isSubmitting || locked}>{t(isSubmitting ? "saving" : "d.save")}</button>
   <button type="button" disabled={disabled || isSubmitting} onClick={() => { if (!isDirty || window.confirm(t("unsaved")))
    close(); }}>{t("d.close")}</button></div>
  <p className="muted">{t("d.privacy")}</p>
 </form>;
}
