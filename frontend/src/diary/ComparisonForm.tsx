import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import type { components } from "../api/schema";
import constraints from "../api/constraints.json";
import { ComparisonSummary } from "./ComparisonSummary";

const COMPACT_RANGE_SEPARATOR = "-";

export type Settings = components["schemas"]["ComparisonSettings"];
export type ComparisonState = components["schemas"]["ComparisonState"];
export type Preview = components["schemas"]["ComparisonPreview"];

type Values = {
  birth_date: string;
  sex: "" | "male" | "female";
  height: string;
  personal_pef: string;
  mode: Settings["mode"];
};
function draft(settings: Settings): Values {
  return {
    birth_date: settings.birth_date ?? "", sex: settings.sex ?? "",
    height: String(settings.height ?? ""), personal_pef: String(settings.personal_pef ?? ""),
    mode: settings.mode,
  };
}
function toSettings(values: Values): Settings {
  return {
    birth_date: values.birth_date || null, sex: values.sex || null,
    height: values.height ? Number(values.height) : null,
    personal_pef: values.mode === "personal" && values.personal_pef ? Number(values.personal_pef) : null,
    mode: values.mode,
  };
}

export function ComparisonForm({initial, disabled, preview, apply, close, current}: {
  initial: ComparisonState;
  disabled: boolean;
  preview: (revision: number, settings: Settings) => Promise<Preview>;
  apply: (preview: Preview, settings: Settings) => Promise<unknown>;
  close: () => void;
  current?: ComparisonState | null;
}) {
  const {t}=useTranslation();
  const [review,setReview]=useState<{preview: Preview; settings: Settings} | null>(null);
  const [base,setBase]=useState(initial);
  const heading=useRef<HTMLHeadingElement>(null);
  const modeInput=useRef<HTMLSelectElement|null>(null);
  const {register,handleSubmit,reset,watch,setValue,formState:{isDirty,errors,isSubmitting}}=
    useForm<Values>({defaultValues:draft(initial.settings)});
  const mode=watch("mode");
  const modeField=register("mode");
  const lastPersonal=(current??base).last_personal_pef;
  useEffect(()=>{
    const leave=(event:BeforeUnloadEvent)=>{if(isDirty)event.preventDefault();};
    window.addEventListener("beforeunload",leave);
    return ()=>window.removeEventListener("beforeunload",leave);
  },[isDirty]);
  useEffect(()=>{if(review)heading.current?.focus();},[review]);

  return <form data-dirty={isDirty} noValidate onSubmit={handleSubmit(async values=>{
    try {
      const settings=toSettings(values);
      setReview({preview:await preview(base.revision,settings),settings});
    } catch {
      // ProfileSettings presents transport, revision and recovery errors.
    }
  })}>
    {!review?<fieldset disabled={disabled||isSubmitting}>
      <label>{t("d.mode")}<select aria-label={t("d.mode")} {...modeField} ref={element=>{modeField.ref(element);modeInput.current=element;}}>
        <option value="predicted">{t("d.predictedMode")}</option>
        <option value="personal">{t("d.personalMode")}</option>
        <option value="none">{t("d.noComparison")}</option>
      </select></label>
      {mode==="predicted"&&<>
        {base.settings.mode==="predicted"&&<ComparisonSummary value={base.comparison}/>}
        <div className="diary-two">
          <label>{t("d.birth")}<input type="date" min={constraints.birthDate.min}
            {...register("birth_date",{validate:value=>!value||value>=constraints.birthDate.min})}/></label>
          <label>{t("d.sex")}<select aria-label={t("d.sex")} {...register("sex")}><option value="">{t("d.unspecified")}</option>
            <option value="male">{t("d.male")}</option><option value="female">{t("d.female")}</option>
          </select></label>
        </div>
        <label>{t("d.height")}<input inputMode="numeric" {...register("height",{
          validate:value=>!value||/^\d+$/.test(value)&&Number(value)>0,
        })}/></label>
        <details><summary>{t("d.methodSources")}</summary><p>{t("d.methodHelp")}</p>
          {constraints.calculationMethods.map(method=><section key={method.id}>
            <p>{t("d.methodLimits",{ages:method.ageRange.join(COMPACT_RANGE_SEPARATOR),male:method.maleHeight.join(COMPACT_RANGE_SEPARATOR),female:method.femaleHeight.join(COMPACT_RANGE_SEPARATOR)})}</p>
            {method.sources.map((url,index)=><p key={url}><a href={url} target="_blank" rel="noreferrer">{t("d.source",{number:index+1})}</a></p>)}
          </section>)}
        </details>
      </>}
      {mode==="personal"&&<>
        <label>{t("d.personal")}<input inputMode="numeric" {...register("personal_pef",{
          validate:value=>mode!=="personal"||/^\d+$/.test(value)&&Number(value)>=constraints.pef.min&&Number(value)<=constraints.pef.max,
        })}/></label>
        {lastPersonal!=null&&<button type="button" className="text-button comparison-last"
          onClick={()=>setValue("personal_pef",String(lastPersonal),{shouldDirty:true,shouldValidate:true})}>
          {t("d.useLastPersonal",{value:lastPersonal})}</button>}
        <p className="muted">{t("d.personalHelpShort")}</p>
      </>}
      {Object.keys(errors).length>0&&<p role="alert" className="error">{t("d.invalid")}</p>}
      <button className="primary">{t("d.preview")}</button>
    </fieldset>:<section className="comparison-review">
      <h3 tabIndex={-1} ref={heading}>{t("d.reviewComparison")}</h3>
      <dl>
        <dt>{t("d.current")}</dt><dd><ComparisonSummary value={review.preview.previous}/></dd>
        <dt>{t("d.proposedComparison")}</dt><dd><ComparisonSummary value={review.preview.proposed}/></dd>
      </dl>
      <p>{t(review.settings.mode==="none"?"d.confirmWithoutComparison":"d.confirmComparison")}</p>
      <div className="actions">
        <button type="button" className="primary" disabled={disabled} onClick={()=>void apply(review.preview,review.settings)}>{t("d.confirm")}</button>
        <button type="button" disabled={disabled} onClick={()=>{setReview(null);requestAnimationFrame(()=>modeInput.current?.focus());}}>{t("d.backToComparison")}</button>
      </div>
    </section>}
    {current&&current.revision!==base.revision&&<section role="alert">
      <p>{t("d.settingsConflict")}</p><ComparisonSummary value={current.comparison}/>
      <button type="button" disabled={disabled} onClick={()=>{reset(draft(current.settings));setBase(current);setReview(null);}}>{t("d.loadCurrent")}</button>
      <button type="button" disabled={disabled} onClick={()=>{setBase(current);setReview(null);}}>{t("d.keepMine")}</button>
    </section>}
    {!review&&<button type="button" className="comparison-close" disabled={disabled} onClick={()=>{if(!isDirty||window.confirm(t("unsaved")))close();}}>{t("d.close")}</button>}
  </form>;
}
