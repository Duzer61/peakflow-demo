import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  createBrowserRouter,
  RouterProvider,
  Link,
  useNavigate,
  useLocation,
} from "react-router-dom";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import i18n from "../locales";
import { brandName, publicLabels } from "../public/content";
import { legalPath, legalTitles } from "../public/legal-routes";
import {
  ApiError,
  authApi,
  UnknownOperation,
  type Flow,
  type Permit,
  type Session,
} from "../api/auth";
import { adminApi } from "../api/admin";
import { registrationEnabled } from "../api/registration";
import { ADMIN_ROOT } from "../admin/common";
import { FieldsForm, loginFields } from "./forms";
import { FlowPanel } from "./FlowPanel";
import { AccountForm, type FormMode } from "./AccountForm";
import { LanguageButton } from "./LanguageButton";
const ProfileSettings = lazy(() => import("../diary/ProfileSettings").then(module => ({default:module.ProfileSettings})));
const Diary = lazy(() => import("../diary/Diary").then(module => ({default: module.Diary})));

const AdminPanel = lazy(() => import("../admin/AdminPanel").then(module => ({ default: module.AdminPanel })));

const MILLISECONDS_PER_SECOND = 1000;
const RATE_LIMIT_ERROR = "errors.rate_limited";
const SESSION_QUERY_KEY = ["session"] as const;

type Mode =
  | "welcome"
  | "login"
  | "registration"
  | "recovery"
  | "profile"
  | "password"
  | "email"
  | "address"
  | "delete";
function tabId() {
  let value = sessionStorage.getItem("peakflow.tab");
  if (!value) {
    value = crypto.randomUUID();
    sessionStorage.setItem("peakflow.tab", value);
  }
  return value;
}

function Shell() {
  const { t } = useTranslation();
  const english = i18n.language === "en";
  const language = english ? "en" : "ru";
  const aboutDiaryPath = english ? "/en/" : "/ru/";
  const query = useQueryClient();
  const csrf = useRef("");
  const refreshSequence = useRef(0);
  const queryRefresh = useRef<number | null>(null);
  const appliedRefresh = useRef<{ sequence: number; state: Session } | null>(null);
  const navigate = useNavigate();
  const location = useLocation();
  const previousPath = useRef(location.pathname);
  const [requestedMode, setMode] = useState<Mode>(() => {
    const action = new URLSearchParams(window.location.search).get("action");
    return action === "login" || action === "registration" ? action : "welcome";
  });
  const registration = useQuery({
    queryKey: ["registrationConfig"],
    queryFn: registrationEnabled,
    retry: false,
  });
  const canRegister = registration.isSuccess && registration.data;
  const mode = requestedMode === "registration" && !canRegister ? "welcome" : requestedMode;
  const [flow, setFlow] = useState<Flow | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState<Permit | null>(null);
  const [resolved, setResolved] = useState(0);
  const [settingsRevision, setSettingsRevision] = useState(0);
  const diaryReturn = useRef<{scroll:number;focus:HTMLElement|null}|null>(null);
  const expireDiary = useCallback(() => setReauth(true), []);
  const [busy, setBusy] = useState(false);
  const [reauth, setReauth] = useState(false);
  const [draftProfile, setDraftProfile] = useState<Session["profile"]>(null);
  const identityRef = useRef<string | null>(null);
  const [retryUntil, setRetryUntil] = useState<number | null>(null);
  const [clock, setClock] = useState(Date.now());
  const retryPending = retryUntil !== null && clock < retryUntil;
  const [identity, setIdentity] = useState<string | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const [browserApi] = useState(() => authApi(() => csrf.current, setPending, null));
  const [administration] = useState(() => adminApi(() => csrf.current));
  useEffect(()=>{
    if(previousPath.current!==location.pathname){
      setMode(current=>["profile","password","email","address","delete"].includes(current)?"welcome":current);
      previousPath.current=location.pathname;
    }
  },[location.pathname]);
  const session = useQuery({
    queryKey: SESSION_QUERY_KEY,
    queryFn: () => refresh("query"),
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    staleTime: Infinity,
  });
  useEffect(()=>{
    const params=new URLSearchParams(location.search);
    if(params.has("action")||params.has("language"))navigate(location.pathname,{replace:true});
    // Параметры ссылки публичной страницы применены только при открытии приложения.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[]);
  const profile = session.data?.profile || (reauth ? draftProfile : null);
  const accountId = profile?.id ?? null;
  // Обработчики сохраняют ID отрисованного профиля даже при параллельном обновлении сессии.
  const api = useMemo(
    () => accountId ? authApi(() => csrf.current, setPending, accountId) : browserApi,
    [accountId, browserApi],
  );

  async function refresh(source: "query" | "manual" = "manual") {
    const sequence = ++refreshSequence.current;
    const fromQuery = source === "query";
    queryRefresh.current = fromQuery ? sequence : null;
    // Отменяем более раннюю запись queryFn в кэш. При перемонтировании
    // начальное HTTP-чтение должно оставаться общим для подписчиков запроса.
    if (!fromQuery) void query.cancelQueries({ queryKey: SESSION_QUERY_KEY, exact: true });
    const state = await browserApi.session();
    // Запоздавший ответ не меняет профиль, CSRF, кэш и результат для явного вызова.
    if (appliedRefresh.current && sequence < appliedRefresh.current.sequence)
      return appliedRefresh.current.state;
    if (fromQuery && queryRefresh.current !== sequence) return state;
    appliedRefresh.current = { sequence, state };
    csrf.current = state.csrf_token;
    if (
      !fromQuery &&
      state.profile &&
      identityRef.current &&
      state.profile.id !== identityRef.current
    ) {
      setFlow(null);
      diaryReturn.current=null;
      setMode("profile");
      sessionStorage.removeItem("peakflow.flow");
      query.clear();
    }
    if (state.profile) {
      setIdentity(state.profile.id);
      identityRef.current = state.profile.id;
      setDraftProfile(state.profile);
    } else if (!fromQuery && identityRef.current) setReauth(true);
    if (!fromQuery) query.setQueryData(SESSION_QUERY_KEY, state);
    return state;
  }
  useEffect(() => {
    if (!session.data) return;
    const id = sessionStorage.getItem("peakflow.flow");
    if (id)
      void api
        .flow(id)
        .then(setFlow)
        .catch(() => setNotice("expired"));
    const probe = () => {
      if (document.visibilityState === "visible")
        void refresh().catch(() => {});
    };
    window.addEventListener("online", probe);
    window.addEventListener("focus", probe);
    return () => {
      window.removeEventListener("online", probe);
      window.removeEventListener("focus", probe);
    };
    // Выполняется после первоначального probe, не после каждой смены session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session.isSuccess]);
  useEffect(() => {
    if (flow?.step !== "code" && !retryPending) return;
    const timer = window.setInterval(() => setClock(Date.now()), MILLISECONDS_PER_SECOND);
    return () => window.clearInterval(timer);
  }, [flow?.step, retryPending]);
  async function run(action: () => Promise<unknown>, success?: () => void) {
    if (busy || pending) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      success?.();
      return true;
    } catch (failure) {
      if (failure instanceof UnknownOperation) setError("unknown");
      else if (failure instanceof ApiError) {
        const failedAt = Date.now();
        const retry = failure.retry;
        setClock(failedAt);
        setRetryUntil(retry && /^[0-9]+$/.test(retry)
          ? failedAt + Number(retry) * MILLISECONDS_PER_SECOND
          : null);
        const invalidCurrentPassword = failure.code === "credentials_invalid" &&
          ["password", "email", "delete"].includes(mode);
        const unavailableNewEmail = failure.code === "email_unavailable" && mode === "email";
        setError(invalidCurrentPassword ? "currentPasswordInvalid" :
          unavailableNewEmail ? "emailChangeUnavailable" : `errors.${failure.code}`);
        if (
          flow &&
          ["flow_expired", "grant_expired", "flow_state_changed"].includes(
            failure.code,
          )
        ) {
          try {
            await setNextFlow(await api.flow(flow.id));
          } catch {
            /* Исходный отказ сохраняется. */
          }
        }
        if (failure.code === "authentication_required") setReauth(true);
      } else setError("errors.storage_unavailable");
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function setNextFlow(value: Flow) {
    setFlow(value);
    sessionStorage.setItem("peakflow.flow", value.id);
    if (value.step === "completed") {
      setMode("welcome");
      sessionStorage.removeItem("peakflow.flow");
      const state = await refresh();
      setNotice(
        state.authenticated
          ? value.purpose === "registration"
            ? "registered"
            : "saved"
          : "completed",
      );
    }
  }
  function choose(next: Mode) {
    if (busy || pending || reauth) return false;
    const form = document.querySelector("form");
    const dirty = form?.dataset.dirty === "true";
    if (dirty && !window.confirm(t("unsaved"))) return false;
    setMode(next);
    setError("");
    setNotice("");
    return true;
  }
  function clearFlow() {
    setFlow(null);
    sessionStorage.removeItem("peakflow.flow");
    setMode("login");
  }
  async function finishDeleted() {
    setFlow(null); setIdentity(null); identityRef.current=null;
    diaryReturn.current=null; setDraftProfile(null); setReauth(false);
    sessionStorage.removeItem("peakflow.flow"); query.clear();
    setMode("welcome"); await refresh(); navigate("/");
  }
  async function checkResult() {
    if (!pending) return;
    setBusy(true);
    try {
      const result = await api.operation(pending.operation_id);
      if (result.state === "committed") {
        setPending(null);
        setResolved(value => value + 1);
        setError("");
        setNotice("completed");
        if (mode === "delete") { await finishDeleted(); return; }
        if (result.resource_id) {
          try {
            await setNextFlow(await api.flow(result.resource_id));
          } catch {
            /* Не каждый ресурс — flow. */
          }
        }
        await refresh();
      } else setError("stillUnknown");
    } catch {
      setError("stillUnknown");
    } finally {
      setBusy(false);
    }
  }
  const activeFlow = flow && flow.step !== "completed";
  const adminVisible = !!profile && !activeFlow && mode === "welcome" &&
    (location.pathname === ADMIN_ROOT || location.pathname.startsWith(ADMIN_ROOT + "/"));
  const pageTitle = activeFlow
    ? flow.step === "new_password"
      ? "newPassword"
      : "checkEmail"
    : mode === "welcome"
      ? profile
        ? location.pathname === "/account"
          ? "profile"
          : "d.title"
        : "welcome"
      : mode === "profile"
        ? "profile"
        : mode === "password"
          ? "changePassword"
          : mode === "email"
            ? "changeEmail"
            : mode === "delete" ? "deleteAccount" : mode;

  const disabled = !!pending || busy || retryPending;
  const emailError = error === "errors.email_invalid" || error === "errors.email_local_part_unsupported"
    ? error : undefined;
  // Только предупреждение с истёкшим сроком ожидания теряет актуальность.
  const showError = error && !emailError &&
    (error !== RATE_LIMIT_ERROR || retryUntil === null || retryPending);
  const formMode =
    mode === "welcome" && location.pathname === "/account" && profile
      ? "profile"
      : mode;
  const diaryVisible=!!profile&&!activeFlow&&!adminVisible&&mode==="welcome"&&location.pathname!=="/account";
  const profileVisible=!!profile&&!activeFlow&&formMode==="profile";
  const sessionReady = session.isSuccess;
  const registrationVisible = sessionReady && !activeFlow && formMode === "registration";
  const guestLanding = sessionReady && !profile && !activeFlow && formMode === "welcome";
  const guestFallback = session.isError && location.pathname === "/";
  const loginVisible = sessionReady && !activeFlow && formMode === "login";
  const guestHome = location.pathname === "/" && (guestLanding || guestFallback);
  const documentTitle = t(loginVisible ? "loginDocumentTitle"
    : guestHome ? "guestDocumentTitle" : "diaryDocumentTitle");
  useLayoutEffect(() => {
    document.documentElement.lang = i18n.language;
    document.title = documentTitle;
  }, [i18n.language, documentTitle]);
  useEffect(() => {
    title.current?.focus();
  }, [sessionReady, mode, flow?.step, location.pathname, identity]);

  const layoutClassName =
    profile && mode === "welcome" && location.pathname !== "/account"
      ? "layout diary-layout"
      : profileVisible
        ? "layout profile-layout"
        : registrationVisible
          ? "layout registration-layout"
          : !sessionReady || guestLanding ? "layout welcome-layout" : "layout";
  const previousDiaryVisible=useRef(diaryVisible);
  const returningDiaryFocus=useRef(false);
  useEffect(()=>{
    if(diaryVisible&&!previousDiaryVisible.current&&diaryReturn.current)returningDiaryFocus.current=true;
    previousDiaryVisible.current=diaryVisible;
    if(diaryVisible&&!disabled&&returningDiaryFocus.current&&diaryReturn.current){
      const saved=diaryReturn.current;
      const frame=requestAnimationFrame(()=>{
        // Явная activity при возврате кратко блокирует кнопки. Фокус переносим
        // только после её завершения, когда исходный контрол снова доступен.
        if(saved.focus?.matches(":disabled"))return;
        window.scrollTo({top:saved.scroll});saved.focus?.focus({preventScroll:true});
        returningDiaryFocus.current=false;
      });
      return ()=>cancelAnimationFrame(frame);
    }
  },[diaryVisible,disabled]);
  const showProfile=()=>{
    const saved={scroll:window.scrollY,focus:document.activeElement instanceof HTMLElement?document.activeElement:null};
    // Вид профиля определяется завершённым маршрутом. Ранний mode=profile
    // оставлял его на корневом URL при прерывании перехода кнопкой Back.
    if(choose("welcome")){diaryReturn.current=saved;navigate("/account");}
  };
  const showDiary=()=>{if(choose("welcome"))navigate("/");};
  const guestDescription = <p className="intro">{t("guestDescription")}</p>;
  const guestAboutLinks = (
    <div className="about-links">
      <a href="/ru/" lang="ru">{publicLabels.ru.about}</a>
      <a href="/en/" lang="en">{publicLabels.en.about}</a>
    </div>
  );
  let content: ReactNode;
  if (activeFlow)
    content = (
      <FlowPanel
        emailError={emailError}
        flow={flow}
        clock={clock}
        disabled={disabled}
        actions={{
          restart: clearFlow,
          verify: (recipient, code) =>
            run(async () =>
              setNextFlow(await api.verify(flow.id, recipient, code)),
            ),
          resend: (recipient) =>
            run(async () => setNextFlow(await api.resend(flow.id, recipient))),
          address: (email) =>
            run(async () => setNextFlow(await api.address(flow.id, email))),
          cancel: () =>
            run(async () => {
              await api.cancel(flow.id);
              clearFlow();
            }),
          complete: (next) =>
            run(async () => {
              await api.complete(flow.id, next);
              clearFlow();
              setMode("welcome");
              await refresh();
            }),
        }}
      />
    );
  else if (
    formMode !== "welcome" &&
    formMode !== "address" &&
    (profile || ["login", "registration", "recovery"].includes(formMode))
  ) {
    content = (
      <AccountForm
        emailError={emailError}
        mode={formMode as FormMode}
        profile={profile || null}
        disabled={disabled}
        choose={choose}
        onSubmit={(v) =>
          run(async () => {
            switch (formMode) {
              case "login":
                await api.login(v.email, v.password);
                await refresh();
                setMode("welcome");
                break;
              case "registration":
                await setNextFlow(
                  await api.register(
                    v.email,
                    v.password,
                    v.name || null,
                    tabId(),
                    {
                      terms_accepted: v.termsAccepted,
                      data_consent_given: v.dataConsentGiven,
                    },
                  ),
                );
                break;
              case "recovery":
                await setNextFlow(await api.recovery(v.email, tabId()));
                break;
              case "profile":
                if (profile) {
                  await api.profile(v.name || null, profile.revision);
                  await refresh();
                  setNotice("saved");
                }
                break;
              case "delete":
                await api.deleteAccount(v.current);
                await finishDeleted();
                break;
              case "password":
                await api.password(v.current, v.next);
                await refresh();
                setMode("profile");
                setNotice("saved");
                break;
              case "email":
                await setNextFlow(
                  await api.emailChange(v.email, v.current, tabId()),
                );
                break;
            }
          })
        }
      />
    );
  } else
    content = profile ? null : (
      <>
        {guestDescription}
        <div className="actions">
          <button className="primary" onClick={() => choose("login")}>{t("guestLogin")}</button>
          {canRegister && (
            <button onClick={() => choose("registration")}>
              {t("registration")}
            </button>
          )}
        </div>
        {guestAboutLinks}
      </>
    );

  return (
    <>
      <header className="site-header">
        <div className="brand">
          <h1>{t("brandName")}</h1>
          {(english || (sessionReady && !guestLanding)) && <span>{t("tagline")}</span>}
        </div>
        <nav aria-label={t("profile")}>
          <LanguageButton />
          {profile && (
            <>
              <button className="text-button" disabled={disabled} onClick={showDiary}>{t("diary")}</button>
              <button className="text-button" disabled={disabled} onClick={showProfile}>{t("profile")}</button>
              {session.data?.admin_role && <Link to={ADMIN_ROOT} className="text-button admin-header-link"
                aria-disabled={disabled || reauth}
                onClick={event => { if (disabled || !choose("welcome")) event.preventDefault(); }}>
                {t("admin.title")}
              </Link>}
              <button
                className="text-button"
                disabled={disabled}
                onClick={() =>
                  void run(async () => {
                    if (document.querySelector("form[data-dirty=\"true\"]") && !window.confirm(t("unsaved"))) return;
                    await api.logout();
                    setFlow(null);
                    setIdentity(null);
                    diaryReturn.current=null;
                    identityRef.current = null;
                    setDraftProfile(null);
                    setReauth(false);
                    clearFlow();
                    query.clear();
                    await refresh();
                    navigate("/");
                  })
                }
              >
                {t("logout")}
              </button>
            </>
          )}
        </nav>
      </header>
      {adminVisible && profile && !reauth ? <Suspense fallback={<p role="status">{t("loading")}</p>}>
        <AdminPanel key={profile.id} api={administration} identity={profile.id} accountEmail={profile.email}
          role={session.data?.admin_role ?? null} />
      </Suspense> : <main className={layoutClassName} inert={reauth}>
        {sessionReady && !guestLanding && <aside>
          <p className="eyebrow">{t("brandName")}</p>
          <h2>{t("tagline")}</h2>
          <div className="breath-line" aria-hidden="true" />
          <p>{t("intro")}</p>
        </aside>}
        <section className="panel" key={identity || "anonymous"}>
          {session.isPending ? (
            <p role="status">{t("loading")}</p>
          ) : session.isError ? (
            <>
              {guestFallback && <><h2>{t("welcome")}</h2>{guestDescription}</>}
              <p role="alert">{t(guestFallback ? "guestSessionError" : "errors.storage_unavailable")}</p>
              <button onClick={() => void session.refetch()}>
                {t("retry")}
              </button>
              {guestFallback && guestAboutLinks}
            </>
          ) : (
            <>
              <h2 ref={title} tabIndex={-1}>{t(pageTitle)}</h2>
              {content}
              {profile&&<>
                <div hidden={!profileVisible}>
                  <Suspense fallback={<p role="status">{t("loading")}</p>}><ProfileSettings key={profile.id} api={api} identity={profile.id} active={profileVisible&&!reauth} disabled={disabled}
                    execute={run} expire={expireDiary} resolved={resolved} pending={!!pending} checking={busy} checkResult={checkResult} changed={()=>setSettingsRevision(value=>value+1)}/></Suspense>
                  <section className="profile-security"><h3>{t("d.security")}</h3><div className="actions">
                    <button disabled={disabled} onClick={()=>choose("password")}>{t("changePassword")}</button>
                    <button disabled={disabled} onClick={()=>choose("email")}>{t("changeEmail")}</button>
                    <button disabled={disabled} onClick={()=>choose("delete")}>{t("deleteAccount")}</button>
                  </div></section>
                  <div className="profile-return">
                    <button className="primary" disabled={disabled} onClick={showDiary}>{t("d.returnToDiary")}</button>
                  </div>
                </div>
                <div hidden={!diaryVisible}>
                  <Suspense fallback={<p role="status">{t("loading")}</p>}><Diary key={profile.id} api={api} identity={profile.id} profileName={profile.name} disabled={disabled} active={diaryVisible&&!reauth}
                    execute={run} expire={expireDiary} resolved={resolved} pending={!!pending} checking={busy} checkResult={checkResult} showProfile={showProfile} settingsRevision={settingsRevision}/></Suspense>
                </div>
              </>}
            </>
          )}
          {showError && (
            <p className="error" role="alert">
              {t(error, { defaultValue: t("errors.internal_error") })}
            </p>
          )}
          {retryPending && (
            <p role="status" className="muted">
              {t("retryAfter", {
                seconds: Math.ceil((retryUntil - clock) / MILLISECONDS_PER_SECOND),
              })}
            </p>
          )}
          {notice && (
            <p className="notice" role="status">
              {t(notice)}
            </p>
          )}
          {pending && (
            <button disabled={busy} onClick={() => void checkResult()}>
              {t("checkResult")}
            </button>
          )}
        </section>
      </main>}
      {reauth && (
        <section className="reauth" aria-label={t("login")}>
          <h2>{t("sessionExpired")}</h2>
          <FieldsForm
            emailError={emailError}
            fields={loginFields}
            submit="login"
            onSubmit={async (v) => {
              try {
                await api.login(v.email, v.password);
                await refresh();
                setReauth(false);
                setError("");
              } catch (failure) {
                setError(failure instanceof ApiError && failure.code === "email_invalid"
                  ? "errors.email_invalid" : "errors.credentials_invalid");
              }
            }}
          />
        </section>
      )}
      <footer>
        {sessionReady && !profile && registration.isSuccess && !canRegister && <>{t("registrationClosed")} · </>}
        {!guestLanding && !guestFallback && <><a href={aboutDiaryPath}>{t("aboutDiary")}</a>{" · "}</>}
        <span>©&nbsp;{new Date().getUTCFullYear()} {brandName[language]}</span>{" · "}
        <a href={legalPath(language, "privacy")}>{legalTitles[language].privacy}</a>{" · "}
        <span>{t("appVersion")}</span>
      </footer>
    </>
  );
}

function PageLoadError() {
  const { t } = useTranslation();
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    title.current?.focus();
  }, []);

  return (
    <main className="panel welcome-fallback page-load-error">
      <h1 ref={title} tabIndex={-1}>{t("pageLoadError")}</h1>
      <button type="button" className="primary" onClick={() => window.location.reload()}>
        {t("reloadPage")}
      </button>
    </main>
  );
}

export function App() {
  const [query] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: false } } }),
  );
  const [router] = useState(() =>
    createBrowserRouter([{ path: "*", element: <Shell />, errorElement: <PageLoadError /> }]),
  );
  return (
    <QueryClientProvider client={query}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
}
