import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ApiError, UnknownOperation, type authApi } from "../api/auth";
import constraints from "../api/constraints.json";
import type { components } from "../api/schema";
import { MeasurementForm, type MeasurementInput, type Measurement } from "./MeasurementForm";
import { Modal } from "./Modal";
import { DATE_RANGE_SEPARATOR, UNAVAILABLE_DISPLAY, fullDate } from "./display";
import "./diary.css";
import { RefreshHelp } from './RefreshHelp';
import { ReportPanel } from "./ReportPanel";
import { Chart, MonthlySummary } from "./Chart";
import { ComparisonSummary } from "./ComparisonSummary";
import { requestedDetail, activePreference, rangeDays, minimumMonthDays, readPreference, savePreference, readAppearance, saveAppearance, type Preference, type Point } from "./chart-model";
import { PERIOD_PRESETS, relative, midnightDelay, adjacentPeriod, rangeEndLimit, type RelativePeriodPreset } from "./calendar";
type S = components["schemas"];
type PeriodPreset = RelativePeriodPreset | "custom";
type Entry = S["HistoryEntry"];
type Form = {
  initial: MeasurementInput;
  id?: string | undefined;
  revision?: number | undefined;
  undoDeletionId?: string;
  key: number;
};
type Conflict = {
  kind: "revision" | "slot" | "gone";
  current?: Entry | undefined;
  sent: MeasurementInput;
};
type Props = {
  showProfile: () => void;
  settingsRevision: number;
  api: ReturnType<typeof authApi>;
  identity: string;
  profileName: string | null;
  disabled: boolean;
  active: boolean;
  resolved: number;
  pending: boolean;
  checking: boolean;
  checkResult: () => Promise<void>;
  execute: (action: () => Promise<unknown>, success?: () => void) => Promise<boolean | undefined>;
  expire: () => void;
};
const timezone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;
export function Diary({ api, identity, profileName, disabled, active, execute, expire, resolved, pending, checking, checkResult, showProfile, settingsRevision }: Props) {
  const { t, i18n } = useTranslation();
  const query = useQueryClient();
  const [zone, setZone] = useState(timezone);
  const [range, setRange] = useState<S["OverviewRequest"] | null>(null);
  const rangeRef = useRef(range);
  rangeRef.current = range;
  const [appearance, setAppearance] = useState(readAppearance);
  const [refreshStatus, setRefreshStatus] = useState("");
  const [preference, setPreference] = useState(readPreference);
  const [displayPreference,setDisplayPreference] = useState(preference);
  const [detailPoint, setDetailPoint] = useState<{point: Point; index: number} | null>(null);
  const chartPosition = useRef(0);
  const detailPanel = useRef<HTMLElement>(null);
  const [chartRestore, setChartRestore] = useState<{left?: number; focus?: number; summary?: boolean}>({});
  const [parent, setParent] = useState<{range: S["OverviewRequest"]; dates: {start:string;end:string}; preset:PeriodPreset; depth:number; scroll:number; chart:number; index:number; summary:boolean} | null>(null);
  const [preset, setPreset] = useState<PeriodPreset>("seven");
  const [dates, setDates] = useState({ start: "", end: "" });
  const [rangeTooLong, setRangeTooLong] = useState(false);
  const [pages, setPages] = useState<S["HistoryPage"][]>([]);
  const [changed, setChanged] = useState(false);
  const [changedDay, setChangedDay] = useState(false);
  const [form, setForm] = useState<Form | null>(null);
  const [conflict, setConflict] = useState<Conflict | null>(null);
  const [message, setMessage] = useState("");
  const [localError, setLocalError] = useState("");
  const [undo, setUndo] = useState<{ measurement: Measurement; deletionId: string } | null>(null);
  const [remaining, setRemaining] = useState(0);
  const hovering = useRef(false), focusing = useRef(false);
  const [paused, setPaused] = useState(false);
  const [reading, setReading] = useState(false);
  const pendingFinish = useRef<(() => void) | null>(null);
  const formCounter = useRef(0);
  const alive = useRef(true);
  const transition = useRef(0);
  const switching = useRef(false);
  const todayKey = ["diary-today", identity, zone];
  const overviewKey = ["diary-overview", identity, range];
  const today = useQuery({ queryKey: todayKey, queryFn: () => api.today(zone), enabled: active, retry: false,
    refetchOnWindowFocus: false, refetchOnReconnect: false, staleTime: Infinity });
  const todayDate = today.data?.local.today;
  const initialPeriod = useQuery({
    queryKey: ["diary-initial-period", identity, zone, todayDate, preference],
    enabled: active && !!todayDate && !range,
    retry: false, refetchOnWindowFocus: false, refetchOnReconnect: false, staleTime: Infinity, gcTime: 0,
    queryFn: async () => {
      const target = (next: "seven" | "fourteen"): S["OverviewRequest"] => {
        const dates = relative(todayDate!, next);
        return { ...dates, timezone: zone, detail: requestedDetail(dates.start, dates.end, preference) };
      };
      const week = target("seven");
      const fortnight = target("fourteen");
      const snapshot = await api.overview(fortnight);
      // Точки снимка покрывают весь запрошенный период независимо от глубины истории.
      if (snapshot.points.some(point => point.start < week.start && point.count > 0))
        return { preset: "fourteen" as const, range: fortnight, snapshot };
      return { preset: "seven" as const, range: week, snapshot: await api.overview(week) };
    },
  });
  const overview = useQuery({ queryKey: overviewKey, queryFn: () => api.overview(range!), enabled: !!range && active,
    retry: false, refetchOnWindowFocus: false, refetchOnReconnect: false, staleTime: Infinity });
  const pointDetails = useQuery({queryKey:["diary-point",identity,range,detailPoint?.point.start,overview.data?.context],
    queryFn:()=>api.overview({start:detailPoint!.point.start,end:detailPoint!.point.start,timezone:zone,detail:"periods"}),
    enabled:!!detailPoint&&active,retry:false,refetchOnWindowFocus:false,refetchOnReconnect:false,staleTime:Infinity});
  // Диапазон подробностей — один день; сопоставляем ревизии, не весь range родителя.
  const matchingDetails = pointDetails.data && overview.data && pointDetails.data.context.measurements_revision===overview.data.context.measurements_revision && pointDetails.data.context.comparison_revision===overview.data.context.comparison_revision && pointDetails.data.context.basis_id===overview.data.context.basis_id ? pointDetails.data : null;
  useEffect(()=>{setDetailPoint(null);},[range]);
  useEffect(()=>{if(detailPoint)detailPanel.current?.focus();},[detailPoint]);
  useEffect(()=>{if(pointDetails.data&&overview.data&&!matchingDetails)setChanged(true);},[pointDetails.data,overview.data,matchingDetails]);
  useEffect(()=>{if(pointDetails.error instanceof ApiError&&pointDetails.error.code==="authentication_required")expire();},[pointDetails.error,expire]);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => {
    // Открытие дневника — явная активность. Фоновые чтения и таймеры idle не продлевают.
    if (active) void execute(() => api.activity());
    // Только открытие/возврат из повторного входа, не каждое обновление callback execute.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);
  useEffect(() => {
    if (!range && initialPeriod.data) {
      const { range: initialRange, preset, snapshot } = initialPeriod.data;
      query.setQueryData(["diary-overview", identity, initialRange], snapshot);
      setDates({ start: initialRange.start, end: initialRange.end });
      setPreset(preset);
      setRange(initialRange);
    }
  }, [initialPeriod.data, range, identity, query]);
  useEffect(() => {
    if ([today.error, initialPeriod.error, overview.error].some(error => error instanceof ApiError && error.code === "authentication_required"))
      expire();
  }, [today.error, initialPeriod.error, overview.error, expire]);
  useEffect(() => {
    if (!active || !range)
      return;
    let stale = false;
    const probe = async () => {
      if (document.visibilityState !== "visible")
        return;
      const newZone = timezone();
      try {
        const [freshToday, freshOverview] = await Promise.all([api.today(newZone), api.overview({ ...range, timezone: newZone })]);
        if (stale || rangeRef.current !== range)
          return;
        if (today.data?.local.today !== freshToday.local.today || zone !== newZone)
          setChangedDay(true);
        setZone(newZone);
        if (!overview.data || freshToday.basis_id === overview.data.context.basis_id)
          query.setQueryData(["diary-today", identity, newZone], freshToday);
        if (overview.data && JSON.stringify(overview.data.context) !== JSON.stringify(freshOverview.context))
          setChanged(true);
      }
      catch (error) {
        if (!stale && error instanceof ApiError && error.code === "authentication_required")
          expire();
      }
    };
    const onProbe = () => { void probe(); };
    window.addEventListener("focus", onProbe);
    window.addEventListener("online", onProbe);
    document.addEventListener("visibilitychange", onProbe);
    // Одно пробуждение на полночь, без опроса session/overview по интервалу.
    const timer = window.setTimeout(onProbe, midnightDelay(zone));
    return () => { stale = true; clearTimeout(timer); window.removeEventListener("focus", onProbe); window.removeEventListener("online", onProbe); document.removeEventListener("visibilitychange", onProbe); };
  }, [active, api, range, zone, identity, today.data?.local.today, overview.data, query, expire]);
  useEffect(() => { if (resolved) {
    const finish = pendingFinish.current;
    pendingFinish.current = null;
    finish?.();
  } }, [resolved]);
  useEffect(() => {
    if (!undo)
      return;
    let previous = performance.now();
    const timer = window.setInterval(() => {
      const now = performance.now();
      const elapsed = now - previous;
      previous = now;
      if (!hovering.current && !focusing.current)
        setRemaining(value => Math.max(0, value - elapsed));
    }, 100);
    return () => clearInterval(timer);
  }, [undo]);
  useEffect(() => { if (undo && remaining <= 0)
    setUndo(null); }, [undo, remaining]);
  const allPages = overview.data ? [overview.data.history, ...pages] : [];
  const days = allPages.flatMap(p => p.days);
  const cursor = allPages.at(-1)?.next_cursor;
  function localFailure(error: unknown) {
    if (error instanceof ApiError) {
      if (error.code === "read_context_changed")
        setChanged(true);
      setLocalError(["validation_failed", "cursor_invalid"].includes(error.code) ? "d.invalid" : `errors.${error.code}`);
    }
    else if (error instanceof UnknownOperation)
      setLocalError("unknown");
    else if (!(error instanceof UnknownOperation))
      setLocalError(navigator.onLine ? "errors.storage_unavailable" : "d.network");
  }
  async function reload(feedback = false) {
    if (!range || reading)
      return;
    setReading(true);
    if (feedback) {setRefreshStatus("d.refreshing");setLocalError("");}
    try {
      const [fresh, freshToday] = await Promise.all([api.overview({ ...range, timezone: zone }), api.today(zone)]);
      if (fresh.context.basis_id !== freshToday.basis_id)
        throw new ApiError("read_context_changed");
      const extra: S["HistoryPage"][] = [];
      let next = fresh.history.next_cursor, count = fresh.history.days.length;
      while (next && count < days.length) {
        const page = await api.history(next);
        extra.push(page);
        count += page.days.length;
        next = page.next_cursor;
      }
      // После смены периода старый ответ может только завершиться, но не менять текущий UI.
      if (!alive.current || rangeRef.current !== range)
        return;
      query.setQueryData(overviewKey, fresh);
      query.setQueryData(todayKey, freshToday);
      setDetailPoint(null);
      setPages(extra);
      setChanged(false);
      if (feedback) setRefreshStatus("d.refreshed");
    }
    catch (error) {
      if (rangeRef.current !== range) return;
      if (feedback) setRefreshStatus("");
      localFailure(error);
      if (error instanceof ApiError && error.code === "authentication_required")
        expire();
    }
      finally {if(!switching.current)setReading(false);}
  }
  const appliedSettings = useRef(settingsRevision);
  useEffect(() => {
    if (active && range && !reading && appliedSettings.current !== settingsRevision) {
      appliedSettings.current = settingsRevision;
      void reload();
    }
  }, [active, range, reading, settingsRevision]);
  const neighbour = (direction: -1 | 1) => range && today.data ? adjacentPeriod(range,direction,today.data.local.today) : null;
  const previousPeriod = neighbour(-1);
  const nextPeriod = neighbour(1);
  const noEarlierMeasurements = previousPeriod && overview.data &&
    overview.data.statistics.measurement_count > 0 && !overview.data.has_earlier_measurements;
  const shiftPeriod = async (direction: -1 | 1) => {
    if (reading || switching.current || overview.isFetching) return;
    const values = neighbour(direction);
    if (values) await applyPeriod(values,preset);
  };
  async function act(action: () => Promise<unknown>, finish: () => void) {
    pendingFinish.current = finish;
    setLocalError("");
    setMessage("");
    return execute(async () => { try {
      return await action();
    }
    catch (error) {
      if (!(error instanceof UnknownOperation))
        pendingFinish.current = null;
      localFailure(error);
      throw error;
    } }, () => { pendingFinish.current = null; if (alive.current)
      finish(); });
  }
  async function open(initial?: MeasurementInput, id?: string, revision?: number) {
    if (disabled || !today.data)
      return;
    setConflict(null);
    setLocalError("");
    const fresh = initial ? today.data : await api.today(zone).catch(error => { localFailure(error); if (error instanceof ApiError && error.code === "authentication_required")
      expire(); return null; });
    if (!fresh || !alive.current)
      return;
    const hour = Number(new Intl.DateTimeFormat("en-GB", { timeZone: zone, hour: "numeric", hourCycle: "h23" }).format(new Date(fresh.local.server_time)));
    setForm({ initial: initial || { date: fresh.local.today, period: hour < 13 ? "am" : "pm", pef: 0, symptoms: { cough: false, breathlessness: false, wheezing: false, chest_tightness: false }, comment: "", timezone: zone }, id, revision, key: ++formCounter.current });
  }
  async function save(value: MeasurementInput, opened: Form | null = form) {
    if (!opened)
      return false;
    return act(async () => {
      try {
        return opened.id
          ? await api.updateMeasurement(opened.id, opened.revision!, { ...value, timezone: zone })
          : await api.createMeasurement({ ...value, timezone: zone }, opened.undoDeletionId);
      }
      catch (error) {
        if (error instanceof ApiError && error.code === "measurement_revision_conflict" && opened.id) {
          setConflict({ kind: "revision", current: await api.measurement(opened.id, zone), sent: value });
        }
        else if (error instanceof ApiError && error.code === "resource_not_found")
          setConflict({ kind: "gone", sent: value });
        else if (error instanceof ApiError && error.code === "measurement_slot_occupied") {
          const day = await api.overview({ start: value.date, end: value.date, timezone: zone, detail: "auto" });
          setConflict({ kind: "slot", current: day.history.days[0]?.[value.period] || undefined, sent: value });
        }
        throw error;
      }
    }, () => { setForm(null); setConflict(null); setMessage("d.saved"); void reload(); });
  }
  function remove(entry: Entry) {
    const raw = entry.measurement;
    let deletionId: string;
    void act(async () => {
      try {
        const result = await api.deleteMeasurement(raw.id, raw.revision);
        deletionId = result.operation_id;
      }
      catch (error) {
        if (error instanceof UnknownOperation) deletionId = error.operation.operation_id;
        throw error;
      }
    }, () => {
      setRemaining(10000);
      setUndo({ measurement: raw, deletionId });
      setMessage("d.deleted");
      void reload();
    });
  }
  function restore() {
    if (!undo) return;
    const { date, period, pef, comment, symptoms } = undo.measurement;
    const opened = {
      initial: { date, period, pef, comment, symptoms, timezone: zone },
      undoDeletionId: undo.deletionId,
      key: ++formCounter.current,
    };
    setUndo(null);
    setForm(opened);
    setConflict(null);
    void save(opened.initial, opened);
  }
  function renderEntry(entry: Entry | null | undefined, period: "am" | "pm", day?: string, expanded = false) {
    const comparison = entry?.comparison;
    const zoneName = comparison?.zone;
    const percent = comparison?.percent_display;
    const predicted = comparison?.mode === "predicted";
    return <article className="measurement-row" key={period}><div><strong>{t(`d.${period}`)}</strong>{entry ? <>
   <p className="measurement-value">{entry.measurement.pef} <small>{t("d.unit")}</small></p>
   <p className={`zone zone-${zoneName ?? "none"}`}>
    {percent && <>{t(predicted ? "d.predictedPercent" : "d.personalPercent", { percent })} · </>}
    {t(`d.${zoneName ?? "noComparison"}`)}
   </p>
   {comparison?.unavailable && <p className="muted">{t(`d.${comparison.unavailable}`)}</p>}
  </> : <p className="muted">{t("d.noEntry")}</p>}</div>
  <div className="row-actions">{entry ? <><button disabled={disabled||!range} onClick={() => open({ ...entry.measurement, timezone: zone }, entry.measurement.id, entry.measurement.revision)}>{t("d.edit")}</button>
   <button disabled={disabled||!range} onClick={() => remove(entry)}>{t("d.remove")}</button></> : <button disabled={disabled||!range} onClick={() => open({ date: day || today.data!.local.today, period, pef: 0, comment: "", symptoms: { cough: false, breathlessness: false, wheezing: false, chest_tightness: false }, timezone: zone })}>{t("d.add")}</button>}</div>
   {entry && <details open={expanded || undefined}>
    <summary>{t("d.viewDetails")}</summary>
    {comparison?.basis_display && <p className="muted">{t(predicted ? "d.predictedBasis" : "d.personalBasis", { value: comparison.basis_display })}</p>}
    <p className="comment">{entry.measurement.comment}</p>
    <ul>{Object.entries(entry.measurement.symptoms).filter(([, value]) => value).map(([key]) => <li key={key}>{t(`d.${key}`)}</li>)}</ul>
   </details>}
  </article>;
  }
  const formatDate = (date: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeZone: "UTC" }).format(new Date(`${date}T12:00:00Z`));
  async function applyPeriod(values: {start:string;end:string}, nextPreset: PeriodPreset) {
    setRangeTooLong(false);
    const token=++transition.current;
    const target={...values,timezone:zone,detail:requestedDetail(values.start,values.end,preference)};
    switching.current=true;setReading(true);setLocalError("");setRefreshStatus("");
    try {
      // Перечитываем даже уже посещённый диапазон и подставляем снимок целиком.
      const fresh=await api.overview(target);
      if(!alive.current||transition.current!==token)return;
      query.setQueryData(["diary-overview",identity,target],fresh);
      rangeRef.current=target;
      setRange(target);setDates(values);setPreset(nextPreset);setDisplayPreference(preference);
      setParent(null);setChartRestore({});setPages([]);setChanged(false);setChangedDay(false);
    } catch(error) {
      if(transition.current!==token)return;
      localFailure(error);
      if(error instanceof ApiError&&error.code==="authentication_required")expire();
    } finally {if(transition.current===token){switching.current=false;setReading(false);}}
  }
  const selected = (next: PeriodPreset) => {
    if(switching.current)return;
    if(next==='custom') {
      if(range)setDates({start:range.start,end:range.end});
      setRangeTooLong(false);
      setPreset(next);return;
    }
    if(today.data)void applyPeriod(relative(today.data.local.today,next),next);
  };
  const selectPoint = (point: Point,index: number) => {
    if(reading||switching.current)return;
    if (overview.data?.detail !== "months") {setDetailPoint({point,index});return;}
    if (!range) return;
    setParent({range,dates,preset,depth:days.length,scroll:window.scrollY,chart:chartPosition.current,index,summary:!!document.activeElement?.closest(".monthly-summary")});
    setChartRestore({}); setDetailPoint(null); setPages([]); setChanged(false);
    setRange({start:point.start,end:point.end,timezone:zone,detail:"days"});
    setDates({start:point.start,end:point.end});
  };
  const returnToOverview = async () => {
    if(!parent || reading)return;
    setReading(true);
    try {
      // После правки внутри месяца родительский RAM-снимок уже устарел. Восстанавливаем
      // глубину на свежем согласованном контексте, не смешивая прежние страницы с новым.
      const fresh=await api.overview(parent.range);
      const extra:S["HistoryPage"][]=[];
      let cursor=fresh.history.next_cursor, count=fresh.history.days.length;
      while(cursor&&count<parent.depth){const page=await api.history(cursor);extra.push(page);count+=page.days.length;cursor=page.next_cursor;}
      if(!alive.current || rangeRef.current!==range)return;
      query.setQueryData(["diary-overview",identity,parent.range],fresh);
      setRange(parent.range);setDates(parent.dates);setPreset(parent.preset);setPages(extra);
      setChartRestore({left:parent.chart,focus:parent.index,summary:parent.summary});setParent(null);setChanged(false);
      const scroll=parent.scroll;
      requestAnimationFrame(()=>window.scrollTo({top:scroll}));
    } catch(error) {
      localFailure(error);
      if(error instanceof ApiError&&error.code==="authentication_required")expire();
    } finally {setReading(false);}
  };
  const changeView = async (next: Preference) => {
    if(!range||reading||switching.current)return;
    // Сохраняем намерение сразу: перезагрузка страницы не должна терять нажатие.
    // Активный control меняется только вместе с успешно загруженным снимком.
    setPreference(next);savePreference(next);
    const target={...range,detail:requestedDetail(range.start,range.end,next)};
    if(target.detail===range.detail){setDisplayPreference(next);return;}
    setReading(true);
    try {
      const fresh=await api.overview(target);
      const extra:S["HistoryPage"][]=[];
      let cursor=fresh.history.next_cursor,count=fresh.history.days.length;
      // Другой вид не должен смешать новую ревизию обзора со старой раскрытой историей.
      while(cursor&&count<days.length){const page=await api.history(cursor);extra.push(page);count+=page.days.length;cursor=page.next_cursor;}
      if(!alive.current||rangeRef.current!==range)return;
      query.setQueryData(["diary-overview",identity,target],fresh);
      setDisplayPreference(next);
      setPages(extra);setChartRestore({left:chartPosition.current});setRange(target);setChanged(false);
    } catch(error) {
      localFailure(error);
      if(error instanceof ApiError&&error.code==="authentication_required")expire();
    } finally {setReading(false);}
  };
  return <div className="diary" aria-busy={reading||initialPeriod.isFetching}>
  <div className="diary-heading"><h3>{t("d.today")}{today.data ? ` · ${formatDate(today.data.local.today)}` : ""}</h3>
   <button className="text-button" disabled={disabled} onClick={showProfile}>{t("profile")}</button></div>
  {today.isPending ? <p role="status">{t("loading")}</p> : today.data && overview.data && today.data.basis_id!==overview.data.context.basis_id ? <p role="status">{t("d.changed")}</p> : today.data ? <div className="today-slots">{renderEntry(today.data.am, "am")}{renderEntry(today.data.pm, "pm")}</div> : <div><p role="alert">{t("errors.storage_unavailable")}</p><button disabled={disabled} onClick={()=>void today.refetch()}>{t("retry")}</button></div>}
  {undo && <div className="undo" role="status" onMouseEnter={() => { hovering.current = true; setPaused(true); }} onMouseLeave={() => { hovering.current = false; setPaused(focusing.current); }} onFocus={() => { focusing.current = true; setPaused(true); }} onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) {
      focusing.current = false;
      setPaused(hovering.current);
    } }}>
   <p>{t("d.deleted")} · {formatDate(undo.measurement.date)} · {t(`d.${undo.measurement.period}`)}</p>
   <button disabled={disabled} onClick={restore}>{t("d.undo")}</button>
   <small>{paused ? t("d.paused") : t("d.seconds", { seconds: Math.ceil(remaining / 1000) })}</small></div>}
  <section className="period-section"><div className="diary-heading"><h3>{t("d.selected")}</h3>
    <span className="refresh-actions"><button className="text-button refresh-button" disabled={disabled || reading || !range} onClick={() => void reload(true)}>{t(refreshStatus==="d.refreshing"?"d.refreshing":"d.refresh")}</button><RefreshHelp/></span></div>
   <p role="status" aria-live="polite" className="refresh-status">{refreshStatus&&t(refreshStatus)}</p>
   <div className="period-picker" role="group" aria-label={t('d.selected')}>
    <div className="period-segments">{PERIOD_PRESETS.map(value=><button type="button" key={value} aria-pressed={!!range&&preset===value} disabled={disabled||!range||reading||overview.isFetching} onClick={()=>selected(value)}>{t(`d.${value}`)}</button>)}</div>
    <button className="custom-period" type="button" aria-pressed={preset==='custom'} disabled={disabled||!range||reading||overview.isFetching} onClick={()=>selected('custom')}>{t('d.custom')}</button>
   </div>
   {preset === "custom" && <form className="range-form" onSubmit={event => {
    event.preventDefault();
    if (switching.current) return;
    if (Date.parse(dates.end) > rangeEndLimit(dates.start)) {
      setLocalError("");
      setRangeTooLong(true);
      return;
    }
    void applyPeriod(dates, "custom");
   }}>
    <label>{t("d.start")}<input type="date" required value={dates.start} onChange={event => {
      setDates({ ...dates, start: event.target.value });
      setRangeTooLong(false);
    }}/></label>
    <label>{t("d.end")}<input type="date" required value={dates.end}
      aria-invalid={rangeTooLong || undefined} aria-describedby={rangeTooLong ? "custom-range-limit" : undefined}
      onChange={event => {
        setDates({ ...dates, end: event.target.value });
        setRangeTooLong(false);
      }}/></label>
    <button disabled={disabled || switching.current}>{t("d.show")}</button>
    {rangeTooLong && <p id="custom-range-limit" className="error range-error" role="alert">
      {t("d.customRangeLimit", { years: constraints.rangeCalendarYears })}
    </p>}
   </form>}
   {changedDay && preset !== "custom" && <button disabled={disabled} onClick={() => selected(preset)}>{t("d.refreshPeriod")}</button>}
   {changedDay && <p role="status">{t("d.changedDay")}</p>}{changed && <p role="status">{t("d.changed")}</p>}
   {parent && <button type="button" disabled={disabled||reading} onClick={()=>void returnToOverview()}>{t("chart.back")}</button>}
   {range && <div className="period-navigation" aria-label={t("chart.periodNavigation")}>
     <button type="button" disabled={disabled||reading||overview.isFetching||!previousPeriod||!overview.data?.has_earlier_measurements} aria-describedby={noEarlierMeasurements ? "no-earlier-measurements" : undefined} onClick={()=>void shiftPeriod(-1)}>← {t("chart.earlier")}</button>
     <p className="muted">{formatDate(range.start)}{DATE_RANGE_SEPARATOR}{formatDate(range.end)}</p>
     <button type="button" disabled={disabled||reading||overview.isFetching||!nextPeriod} onClick={()=>void shiftPeriod(1)}>{t("chart.later")} →</button>
   </div>}
   {noEarlierMeasurements && <p className="muted period-help" id="no-earlier-measurements">{t("chart.noEarlierMeasurements")}</p>}
   {!range&&initialPeriod.isError ? <><p role="alert">{t("errors.storage_unavailable")}</p>
     <button type="button" disabled={disabled||initialPeriod.isFetching} onClick={()=>void initialPeriod.refetch()}>{t("retry")}</button></>
    : overview.isPending ? <p role="status">{t("loading")}</p> : overview.data ? <>
    {!parent && range && <div className="chart-preference" role="group" aria-label={t("chart.data")}>
      {(["auto","days","months"] as const).filter(value=>value!=="months"||rangeDays(range.start,range.end)>=minimumMonthDays).map(value=><button key={value} disabled={disabled||reading} aria-pressed={activePreference(range.start,range.end,displayPreference)===value} onClick={()=>void changeView(value)}>{t(`chart.${value}`)}</button>)}
    </div>}
    <Chart appearanceControl={<div className="chart-preference chart-appearance" role="group" aria-label={t("chart.view")}><span>{t("chart.view")}</span>
      {(["lines","bars"] as const).map(value=><button key={value} disabled={disabled||reading} aria-pressed={appearance===value} onClick={()=>{setAppearance(value);saveAppearance(value);setChartRestore({left:chartPosition.current});}}>{t(`chart.${value}`)}</button>)}
    </div>} appearance={appearance} key={`${range?.start}/${range?.end}/${overview.data.detail}`} overview={overview.data} selected={selectPoint} initialScroll={chartRestore.left} restoreFocus={chartRestore.focus} restoreSummary={chartRestore.summary} focusHeading={!!parent} onPosition={left=>{chartPosition.current=left;}}/>
    {detailPoint&&<section className="chart-details" ref={detailPanel} tabIndex={-1} aria-label={t("chart.details")}>
      <div className="diary-heading"><h4>{formatDate(detailPoint.point.start)}{detailPoint.point.period?` · ${t(`d.${detailPoint.point.period}`)}`:""}</h4>
      <button type="button" onClick={()=>{setChartRestore({left:chartPosition.current,focus:detailPoint.index});setDetailPoint(null);}}>{t("chart.close")}</button></div>
      {overview.data.detail==="days"&&<p>{t("d.mean")}: {detailPoint.point.mean?.display??UNAVAILABLE_DISPLAY} {t("d.unit")}</p>}
      {matchingDetails ? <>{(!detailPoint.point.period||detailPoint.point.period==="am")&&renderEntry(matchingDetails.history.days[0]?.am,"am",detailPoint.point.start,true)}
        {(!detailPoint.point.period||detailPoint.point.period==="pm")&&renderEntry(matchingDetails.history.days[0]?.pm,"pm",detailPoint.point.start,true)}</>:
        pointDetails.isPending?<p role="status">{t("loading")}</p>:<><p role="alert">{t(pointDetails.data?"d.changed":"errors.storage_unavailable")}</p><button onClick={()=>void pointDetails.refetch()}>{t("chart.retryDetails")}</button></>}
    </section>}
    <ReportPanel preference={parent?"days":displayPreference} api={api} range={overview.data.context.range} detail={overview.data.detail} appearance={appearance} name={profileName}
      active={active} disabled={disabled} count={overview.data.statistics.measurement_count} expire={expire}
      resolved={resolved} pending={pending} execute={execute}/>
    {overview.data.detail==="months"&&<MonthlySummary points={overview.data.points} selected={selectPoint}/>}
    <ComparisonSummary value={overview.data.comparison}/>
    <dl className="diary-statistics">{[["count", overview.data.statistics.measurement_count], ["mean", overview.data.statistics.average?.display ?? UNAVAILABLE_DISPLAY],
        ["maximum", overview.data.statistics.maximum_pef ?? UNAVAILABLE_DISPLAY], ["coverage", overview.data.statistics.coverage?.display ?? UNAVAILABLE_DISPLAY], ["amMean",overview.data.statistics.am_mean?.display??UNAVAILABLE_DISPLAY], ["pmMean",overview.data.statistics.pm_mean?.display??UNAVAILABLE_DISPLAY], ["fullDays",overview.data.statistics.complete_days]].map(([key, value]) => <div key={key}><dt>{t(["amMean","pmMean","fullDays"].includes(String(key))?`chart.${key}`:`d.${key}`)}</dt><dd>{value}</dd></div>)}</dl>
    {overview.data.statistics.coverage&&!overview.data.statistics.coverage.sufficient&&<p className="muted">{t(overview.data.statistics.measurement_count?"chart.insufficient":"chart.empty")}</p>}
    <p className="muted">{t("d.coverage")}: {t("chart.expected",{count:overview.data.statistics.measurement_count,expected:overview.data.statistics.expected_slots})}</p>
    <details><summary>{t("chart.sourceCounts")}</summary><ul>{(["green","yellow","red","without_comparison"] as const).map(zone=><li key={zone}>{t(zone==="without_comparison"?"d.noComparison":`d.${zone}`)}: {overview.data!.statistics[`${zone}_count`]}</li>)}</ul></details>
    <div className="diary-heading"><h3>{t("d.history")}</h3><button className="primary" disabled={disabled} onClick={() => open()}>{t("d.add")}</button></div>
    {!days.length && <p>{t("d.noData")}. {t("d.first")}.</p>}
    {days.map(day => <section className="history-day" key={day.date}><h4>{formatDate(day.date)}</h4>{renderEntry(day.am, "am", day.date)}{renderEntry(day.pm, "pm", day.date)}</section>)}
    {cursor && <button disabled={disabled || reading || changed} onClick={async () => { setReading(true); try {
      const next = await api.history(cursor);
      // Поздняя порция прежнего периода не попадает в новую историю.
      if (alive.current && rangeRef.current === range) {
        const current=query.getQueryData<S["Overview"]>(overviewKey);
        if (current && JSON.stringify(current.context)===JSON.stringify(next.context))
          setPages(previous=>[...previous,next]);
        else setChanged(true);
      }
    }
    catch (error) {
      if (rangeRef.current === range) localFailure(error);
    }
    finally {
      setReading(false);
    } }}>{t("d.more")}</button>}
   </> : <p role="alert">{t("d.invalid")}</p>}
  </section>
  {message && <p className="notice" role="status">{t(message)}</p>}
  {!form && localError && <p role="alert" className="error">{t(localError, { defaultValue: t("errors.internal_error") })}</p>}
  {form && <Modal title={t(form.id ? "d.edit" : "d.add")} suspended={!active} disabled={disabled} close={() => setForm(null)}>
   <MeasurementForm key={form.key} initial={form.initial} disabled={disabled} locked={!!conflict} submit={save} close={() => setForm(null)}>
    {localError && <p role="alert" className="error">{t(localError, { defaultValue: t("errors.internal_error") })}</p>}
    {pending && <button type="button" disabled={checking} onClick={() => void checkResult()}>{t("checkResult")}</button>}
    {conflict && <section className="conflict" role="alert"><h3>{t(`d.${conflict.kind === "revision" ? "conflict" : conflict.kind === "slot" ? "occupied" : "gone"}`)}</h3>
     <h4>{t("d.yours")}</h4><MeasurementSummary value={conflict.sent}/>
     {conflict.current && <><h4>{t("d.current")}</h4><MeasurementSummary value={conflict.current.measurement} compare={conflict.sent}/></>}
     <div className="actions">{conflict.kind === "revision" && conflict.current && <>
      <button type="button" disabled={disabled} onClick={() => open({ ...conflict.current!.measurement, timezone: zone }, form.id, conflict.current!.measurement.revision)}>{t("d.loadCurrent")}</button>
      <button type="button" disabled={disabled} onClick={() => { setForm({ ...form, revision: conflict.current!.measurement.revision }); setConflict(null); setLocalError(""); }}>{t("d.keepMine")}</button></>}
     {conflict.kind === "gone" && <button type="button" disabled={disabled} onClick={() => { setForm({ ...form, id: undefined, revision: undefined }); setConflict(null); setLocalError(""); }}>{t("d.createMine")}</button>}
     {conflict.kind === "slot" && <><button type="button" disabled={disabled} onClick={() => { if (conflict.current && window.confirm(t("unsaved")))
          open({ ...conflict.current.measurement, timezone: zone }, conflict.current.measurement.id, conflict.current.measurement.revision); }}>{t("d.openExisting")}</button>
     <button type="button" disabled={disabled} onClick={() => { setConflict(null); setLocalError(""); }}>{t("d.backForm")}</button></>}</div>
    </section>}
   </MeasurementForm>
  </Modal>}

 </div>;
}
function MeasurementSummary({ value, compare }: {
  value: MeasurementInput | Measurement;
  compare?: MeasurementInput;
}) {
  const { t, i18n } = useTranslation();
  return <dl className="measurement-summary">{["date", "period", "pef", "comment"].map(key => <div key={key} className={compare && value[key as keyof typeof value] !== compare[key as keyof typeof compare] ? "different" : ""}>
  <dt>{t(`d.${key}`)}</dt><dd>{key === "date" ? fullDate(value.date, i18n.language) : key === "period" ? t(`d.${value.period}`) : String(value[key as keyof typeof value])}</dd></div>)}
  <div className={compare && JSON.stringify(value.symptoms) !== JSON.stringify(compare.symptoms) ? "different" : ""}><dt>{t("d.details")}</dt><dd>{Object.entries(value.symptoms).filter(([, v]) => v).map(([key]) => t(`d.${key}`)).join(", ") || UNAVAILABLE_DISPLAY}</dd></div></dl>;
}
