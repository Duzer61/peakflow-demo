import { useState } from "react";
import { NavLink, useLocation, useMatch } from "react-router-dom";
import { useTranslation } from "react-i18next";
import type { ActivityPeriod, AdminAPI, AdminRole } from "../api/admin";
import { ADMIN_ROOT, ADMIN_USERS, FocusHeading } from "./common";
import { Overview } from "./Overview";
import { UserDetails } from "./UserDetails";
import { initialUsersQuery, Users } from "./Users";
import "./admin.css";

const activityPeriods: readonly ActivityPeriod[] = [7, 30];

export function AdminPanel({ api, identity, accountEmail, role }: {
  api: AdminAPI; identity: string; accountEmail: string; role: AdminRole | null;
}) {
  const { t } = useTranslation();
  const [userFilters, setUserFilters] = useState(initialUsersQuery);
  const location = useLocation();
  const card = useMatch(ADMIN_USERS + "/:id");
  const target = card?.params.id;
  const people = !!target || location.pathname === ADMIN_USERS;
  const title = target ? "card" : people ? "users" : "overview";
  const deleted = location.state?.accountDeleted === true;

  return <main className="admin-layout">
    {role && <nav className="admin-nav" aria-label={t("admin.title")}>
      <NavLink to={ADMIN_ROOT} end>{t("admin.overview")}</NavLink>
      <NavLink to={ADMIN_USERS}>{t("admin.users")}</NavLink>
    </nav>}
    <section className="panel admin-panel">
      <div className="admin-panel-heading">
        <FocusHeading key={location.pathname}>{t(role ? `admin.${title}` : "admin.title")}</FocusHeading>
        {role && <div className="admin-period" role="group" aria-label={t("admin.activityPeriod")}>
          {activityPeriods.map(days => <label key={days}>
            <input type="radio" name="admin-activity-period" checked={userFilters.period_days === days}
              onChange={() => setUserFilters(current => ({ ...current, period_days: days, page: 1 }))} />
            <span>{t("admin.periodDays", { days })}</span>
          </label>)}
        </div>}
      </div>
      {role ? <>
        {!people && <p className="muted admin-lead">{t("admin.overviewHelp")}</p>}
        {deleted && people && !target && <p role="status" className="notice">{t("admin.deleted")}</p>}
        {target ? <UserDetails key={target} api={api} identity={identity} role={role} target={target}
          period={userFilters.period_days} />
          : people ? <Users api={api} identity={identity} filters={userFilters} setFilters={setUserFilters} />
          : <Overview api={api} identity={identity} accountEmail={accountEmail} period={userFilters.period_days} />}
      </> : <p role="alert">{t("errors.admin_forbidden")}</p>}
    </section>
  </main>;
}
