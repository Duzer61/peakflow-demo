import { useCallback, useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, type authApi } from "../api/auth";
import type { components } from "../api/schema";
import constraints from "../api/constraints.json";
import { brandName } from "../public/content";
import { rangeDays, resolvedDetail, minimumMonthDays, type Preference } from "./chart-model";
import { Modal } from "./Modal";
import { UNAVAILABLE_DISPLAY } from "./display";

type S = components["schemas"];
type Props = {
  api: Pick<ReturnType<typeof authApi>, "reportCurrent" | "createReport"> & Partial<Pick<ReturnType<typeof authApi>,"report"|"downloadReport"|"acknowledgeReport">>;
  range: S["DateRange"]; detail: S["ReportRequest"]["detail"]; name: string | null;
  appearance?: "lines" | "bars"; preference?: Preference;
  active: boolean; disabled: boolean; count: number; expire: () => void; resolved: number; pending: boolean;
  execute: (action:()=>Promise<unknown>)=>Promise<boolean|undefined>;
};
const words = {
  ru: {title:"PDF отчёт",quick:"Быстрый отчёт",settings:"Настроить отчёт",change:"Изменить настройки",auto:"Авто",days:"По дням",months:"По месяцам",lines:"Линии",bars:"Столбики",periods:"Отдельные утро/вечер",actual:"Представление",rateNext:"Новый отчёт можно будет создать {{date}} в {{time}}.",name:"Имя в отчёте",start:"Начало периода PDF",end:"Конец периода PDF",
    comments:"Включить комментарии",make:"Сформировать PDF",close:"Закрыть",download:"Скачать PDF",retry:"Повторить скачивание",
    nameLength:"Имя должно быть не длиннее {{limit}} кодовых точек.",filePrefix:`${brandName.ru}-отчёт`,
    queued:"Ожидает формирования",preparing:"Формируем отчёт…",rendering:"Формируем отчёт…",ready:"PDF готов",failed:"Не удалось сформировать PDF",cancelled:"Формирование отменено",expired:"Срок скачивания истёк",
    empty:"В этом периоде нет измерений. Измените даты.",nameHelp:"Это имя появится только в PDF.",
    budget:"Комментариев: {{total}} кодовых точек, предел {{limit}}. Сократите период либо отключите комментарии. Текст не обрезается.",
    error:"Не удалось получить данные. Ввод и последний статус сохранены.",until:"Доступен до",capacity:"Очередь заполнена. Повторите позже.",rate:"Достигнут лимит по отчетам.",active:"Уже есть активный отчёт. Дождитесь завершения; введённые параметры сохранены.",
    transfer:"Не удалось скачать файл. Повторите скачивание, пока файл доступен.",new:"Параметры нового отчёта",format:"Формат сохранённого отчёта несовместим. Создайте новый отчёт.",lost:"Готовый файл утрачен. Создайте новый отчёт.",timeout:"Время формирования истекло. Можно явно создать новый отчёт.",range:"Проверьте даты: не ранее 2010 года, без будущих дат, максимум пять календарных лет."},
  en: {title:"PDF report",quick:"Quick report",settings:"Configure report",change:"Change settings",auto:"Auto",days:"By day",months:"By month",lines:"Lines",bars:"Bars",periods:"Separate morning/evening",actual:"Chart detail",rateNext:"You can create another report on {{date}} at {{time}}.",name:"Report name",start:"PDF start date",end:"PDF end date",comments:"Include comments",make:"Generate PDF",close:"Close",download:"Download PDF",retry:"Retry download",
    nameLength:"The name must be at most {{limit}} code points.",filePrefix:`${brandName.en}-report`,
    queued:"Waiting to generate",preparing:"Generating report…",rendering:"Generating report…",ready:"PDF ready",failed:"Could not generate PDF",cancelled:"Report cancelled",expired:"Download expired",
    empty:"No measurements in this period. Change the dates.",nameHelp:"This name will appear only in the PDF.",
    budget:"Comments: {{total}} code points; limit {{limit}}. Shorten the period or exclude comments. Text is never truncated.",error:"Could not retrieve data. Your input and last status are preserved.",until:"Available until",capacity:"The queue is full. Try again later.",rate:"Report limit reached.",active:"A report is already active. Wait for it to finish; your input is preserved.",
    transfer:"Download failed. Retry while the file remains available.",new:"New report settings",format:"Saved report format is incompatible. Create a new report.",lost:"The ready file is missing. Create a new report.",timeout:"Report generation timed out. You can explicitly create a new report.",range:"Check dates: from 2010, no future dates, up to five calendar years."},
};
export function ReportPanel({api,range,detail,name,appearance="lines",preference="auto",active,disabled,count,expire,resolved,pending,execute}:Props) {
  const {i18n}=useTranslation(); const en=i18n.language.startsWith("en"); const w=words[en?"en":"ru"];
  const [open,setOpen]=useState(false), [draft,setDraft]=useState<Omit<S["ReportRequest"],"operation">|null>(null);
  const [mode,setMode]=useState<Preference>(preference);
  const [quickError,setQuickError]=useState<Omit<S["ReportRequest"],"operation">|null>(null);
  const [readError,setReadError]=useState(false);
  const [retryAt,setRetryAt]=useState<number|null>(null), [creating,setCreating]=useState(false);
  const submitting=useRef(false), quickPreference=useRef<Preference>(preference);
  const [available,setAvailable]=useState<S["ReportStatus"][]>([]);
  const [job,setJob]=useState<S["ReportStatus"]|null>(null), [error,setError]=useState(""), [total,setTotal]=useState<number|null>(null);
  const [pulseId,setPulseId]=useState<string|null>(null);
  const [localDownloaded,setLocalDownloaded]=useState<ReadonlySet<string>>(()=>new Set());
  const unacknowledged=useRef(new Set<string>());
  const observedPending=useRef<string|null>(null);
  const [saving,setSaving]=useState(false), [now,setNow]=useState(Date.now());
  const downloadId=useId(), nameHelpId=useId();
  const trigger=useRef<HTMLButtonElement>(null), returnFocus=useRef<HTMLButtonElement|null>(null), wasOpen=useRef(false);
  useEffect(()=>{if(wasOpen.current&&!open)(returnFocus.current??trigger.current)?.focus();wasOpen.current=open;},[open]);
  const alive=useRef(true), downloading=useRef<AbortController|null>(null), reading=useRef<number|null>(null);
  const generation=useRef(0);
  const visibleJob=job?.state==="ready"&&job.available_until&&now>=Date.parse(job.available_until)?{...job,state:"expired" as const}:job;
  const busyJob=!!job&&["queued","preparing","rendering"].includes(job.state);
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;generation.current++;downloading.current?.abort();};},[]);
  const acknowledge=useCallback(async(id:string)=>{
    if(!api.acknowledgeReport)return;
    try {
      await api.acknowledgeReport(id);
      unacknowledged.current.delete(id);
    } catch(failure) {
      if(failure instanceof ApiError && ["report_expired","resource_not_found"].includes(failure.code))
        unacknowledged.current.delete(id);
    }
  },[api]);
  const read=useCallback(async(allowPulse=false)=>{
    const version=generation.current;
    if(!active||reading.current===version||document.visibilityState==="hidden")return;
    // A discarded request must not block the new effect or the post-admission refresh.
    reading.current=version;
    try {
      const current=await api.reportCurrent();
      if(alive.current&&generation.current===version){
        const newest=current.available[0];
        if(allowPulse && newest?.id===observedPending.current && !newest.downloaded)
          setPulseId(newest.id);
        observedPending.current=["queued","preparing","rendering"].includes(current.state)?current.id:null;
        setJob(current);setAvailable(current.available);setReadError(false);
      }
    }
    catch(failure){if(!alive.current||generation.current!==version)return;
      if(failure instanceof ApiError&&failure.code==="authentication_required")expire();
      else if(failure instanceof ApiError&&failure.code==="resource_not_found"){setJob(null);setAvailable([]);setReadError(false);}
      else setReadError(true);
    } finally {if(reading.current===version)reading.current=null;}
  },[api,active,expire]);
  useEffect(()=>{generation.current++;if(!active){downloading.current?.abort();observedPending.current=null;setPulseId(null);return;}void read();
    const refresh=()=>{
      void read();
      if(document.visibilityState==="visible")
        for(const id of unacknowledged.current)void acknowledge(id);
    }; document.addEventListener("visibilitychange",refresh);window.addEventListener("focus",refresh);window.addEventListener("online",refresh);
    return()=>{generation.current++;document.removeEventListener("visibilitychange",refresh);window.removeEventListener("focus",refresh);window.removeEventListener("online",refresh);};
  },[read,resolved,acknowledge]);
  useEffect(()=>{if(!active||!busyJob)return;const timer=setInterval(()=>void read(true),5000);return()=>clearInterval(timer);},[active,open,busyJob,read]);
  useEffect(()=>{if(!active||(!available.length&&job?.state!=="ready"))return;const timer=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer);},[active,available.length,job?.state]);
  const currentParameters=()=>({range:{...range},detail,appearance,language:en?"en" as const:"ru" as const,name,include_comments:true});
  const show=(parameters=currentParameters(), selectedMode=preference)=>{returnFocus.current=document.activeElement instanceof HTMLButtonElement?document.activeElement:null;setDraft(parameters);setMode(selectedMode);setError("");setTotal(null);setOpen(true);void read();};
  const close=()=>{setOpen(false);setDraft(null);};
  const changeRange=(dates:S["DateRange"], selected=mode)=>{
    if(draft)setDraft({...draft,range:dates,detail:resolvedDetail(dates.start,dates.end,selected)});
  };
  const files=available.filter(item=>item.available_until&&Date.parse(item.available_until)>now);
  const latest=files[0];
  const readyFormat=new Intl.DateTimeFormat(en?"en":"ru",{
    year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",
    timeZone:"UTC",hourCycle:"h23",
  });
  function downloadControl(item:S["ReportStatus"], id:string, main=false) {
    if(!item.ready_at)return null;
    const offset=item.ready_utc_offset_seconds;
    const wallTime=Date.parse(item.ready_at)+(offset??0)*1000;
    const highlighted=main&&!item.downloaded&&!localDownloaded.has(item.id);
    return <div className="report-download" key={item.id}>
      <button type="button" className={highlighted?`report-download-unread${pulseId===item.id?" report-download-pulse":""}`:undefined}
        disabled={disabled||saving} aria-describedby={id} onClick={()=>void download(item)}>{w.download}</button>
      <time id={id} dateTime={item.ready_at}>{readyFormat.format(wallTime)}{offset==null?" UTC":""}</time>
    </div>;
  }
  const errorText=(code:string)=>code==="report_comments_limit"?"budget":code==="report_empty"?"empty":code==="report_active"?"active":code==="report_capacity"?"capacity":code==="report_rate_limited"?"rate":code==="report_format_unsupported"?"format":code==="report_file_lost"?"lost":code==="report_timeout"?"timeout":code==="report_render_failed"?"failed":code==="range_invalid"||code==="validation_failed"?"range":"error";
  const formatBudget=(value:number|null)=>w.budget.replace("{{total}}",String(value??UNAVAILABLE_DISPLAY)).replace("{{limit}}",String(constraints.reportComments.maxCodePoints));
  async function submit(parameters=draft, quick=false){if(!parameters||busyJob||submitting.current||disabled||pending)return;
    if([...(parameters.name??"")].length>constraints.name.maxCodePoints){setError("nameLength");return;}
    if(quick)quickPreference.current=preference;else setQuickError(null);
    setError("");setTotal(null);setRetryAt(null);submitting.current=true;setCreating(true);
    try{await execute(async()=>{try{const result=await api.createReport({...parameters,language:en?"en":"ru"});if(alive.current){generation.current++;observedPending.current=result.id;setJob(result);setQuickError(quick?parameters:null);void read(true);}}
      catch(failure){if(quick)setQuickError(parameters);
        if(failure instanceof ApiError&&failure.code!=="authentication_required"){setError(errorText(failure.code));setTotal(failure.commentCodepoints??null);
          if(failure.code==="report_rate_limited"&&failure.retry&&/^\d+$/.test(failure.retry)){
            const deadline=Date.now()+Number(failure.retry)*1000;
            if(Number.isSafeInteger(deadline)&&Number.isFinite(new Date(deadline).getTime()))setRetryAt(deadline);
          }
          if(failure.code==="report_active")void read();return;}throw failure;}});
    }finally{submitting.current=false;if(alive.current)setCreating(false);}
  }
  async function download(selected=visibleJob){if(!selected||selected.state!=="ready"||!api.downloadReport||saving)return;
    setSaving(true);setError("");const controller=new AbortController();downloading.current=controller;
    try{const {blob,fileTimestamp}=await api.downloadReport(selected.id,controller.signal);if(!active||!alive.current||controller.signal.aborted)return;
      const url=URL.createObjectURL(blob);const link=document.createElement("a");link.href=url;link.download=`${w.filePrefix}_${fileTimestamp}.pdf`;link.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
      setLocalDownloaded(previous=>new Set(previous).add(selected.id));
      if(api.acknowledgeReport){
        unacknowledged.current.add(selected.id);
        void acknowledge(selected.id);
      }
    }catch(failure){if(!controller.signal.aborted&&alive.current){setError(failure instanceof ApiError&&failure.code==="report_file_lost"?"lost":failure instanceof ApiError&&failure.code==="report_expired"?"expired":"transfer");if(failure instanceof ApiError&&failure.code==="authentication_required")expire();}}
    finally{if(alive.current)setSaving(false);}
  }
  const retryMessage=retryAt===null?"":w.rateNext
    .replace("{{date}}",new Intl.DateTimeFormat(en?"en":"ru",{
      day:"numeric",month:"long",timeZone:range.timezone,
    }).format(retryAt))
    .replace("{{time}}",new Intl.DateTimeFormat(en?"en":"ru",{
      hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23",timeZone:range.timezone,
    }).format(retryAt));
  const errorMessage=error==="budget"?formatBudget(total):error==="rate"
    ?[w.rate,retryMessage].filter(Boolean).join(" ")
    :(w[error as keyof typeof w]??w.error).replace("{{limit}}",String(constraints.name.maxCodePoints));
  const jobMessage=visibleJob?.error_code ? errorText(visibleJob.error_code) : null;
  const visibleStatus = visibleJob?.state === "ready" && (visibleJob.downloaded || localDownloaded.has(visibleJob.id))
    ? null : visibleJob?.state;
  const queueDots = visibleStatus === "queued" && (
    <span className="report-queue-dots" aria-hidden="true"><span/><span/><span/></span>
  );
  return <section className="report-panel" aria-label={w.title}>
    <div className="report-header"><strong>{w.title}</strong>
      <div className="report-create-actions">
        <button type="button" disabled={disabled||busyJob||creating||pending||count===0} onClick={()=>void submit({...currentParameters(),include_comments:false},true)}>{w.quick}</button>
        <button ref={trigger} type="button" disabled={disabled} onClick={()=>show()}>{w.settings}</button>
      </div>
      {latest&&downloadControl(latest,downloadId,true)}
      {visibleStatus&&<p className="report-status" role="status">{w[visibleStatus]}{queueDots}</p>}
    </div>
    {jobMessage&&<p>{jobMessage==="budget"?formatBudget(visibleJob?.comment_codepoints??null):w[jobMessage as keyof typeof w]}</p>}
    {readError&&<p role="alert">{w.error}</p>}
    {!open&&error&&<p role="alert">{errorMessage}</p>}
    {!open&&quickError&&(!!error||visibleJob?.state==="failed"||visibleJob?.state==="cancelled")&&<button type="button" disabled={disabled} onClick={()=>show(quickError,quickPreference.current)}>{w.change}</button>}
    {open&&draft&&<Modal title={w.title} suspended={!active} disabled={disabled||saving||creating} close={close}>
      {visibleStatus&&<div role="status"><strong>{w[visibleStatus]}</strong>{queueDots}</div>}
      {files.length>0&&<ul className="report-files">{files.map(item=><li key={item.id}>{downloadControl(item,`${downloadId}-${item.id}`)}</li>)}</ul>}
      <form onSubmit={event=>{event.preventDefault();void submit();}}>
        <label>{w.start}<input type="date" min="2010-01-01" required value={draft.range.start} disabled={disabled} onChange={e=>changeRange({...draft.range,start:e.target.value})}/></label>
        <label>{w.end}<input type="date" min={draft.range.start} required value={draft.range.end} disabled={disabled} onChange={e=>changeRange({...draft.range,end:e.target.value})}/></label>
        <div className="chart-preference" role="group" aria-label={en?"PDF grouping":"Группировка PDF"}>
          {(["auto","days","months"] as const).map(value=><button key={value} type="button" disabled={disabled||(value==="months"&&rangeDays(draft.range.start,draft.range.end)<minimumMonthDays)} aria-pressed={mode===value} onClick={()=>{setMode(value);changeRange(draft.range,value);}}>{w[value]}</button>)}
        </div>
        <div className="chart-preference" role="group" aria-label={en?"PDF chart type":"Тип графика PDF"}>
          {(["lines","bars"] as const).map(value=><button key={value} type="button" disabled={disabled} aria-pressed={draft.appearance===value} onClick={()=>setDraft({...draft,appearance:value})}>{w[value]}</button>)}
        </div>
        <p className="muted">{w.actual}: {w[draft.detail]} · {w[draft.appearance??"lines"]}</p>
        <label>{w.name}<input aria-describedby={nameHelpId} value={draft.name??""} disabled={disabled} onChange={e=>setDraft({...draft,name:e.target.value||null})}/></label>
        <p id={nameHelpId} className="muted report-name-help">{w.nameHelp}</p>
        <label className="checkbox"><input type="checkbox" checked={draft.include_comments??true} disabled={disabled} onChange={e=>setDraft({...draft,include_comments:e.target.checked})}/>{w.comments}</label>
        {count===0&&draft.range.start===range.start&&draft.range.end===range.end&&<p>{w.empty}</p>}
        {error&&<p role="alert">{errorMessage}</p>}
        <div className="report-actions"><button disabled={disabled||busyJob||creating||saving||pending||(count===0&&draft.range.start===range.start&&draft.range.end===range.end)}>{w.make}</button>
        <button type="button" disabled={saving||creating} onClick={close}>{w.close}</button></div>
      </form>
    </Modal>}
  </section>;
}
