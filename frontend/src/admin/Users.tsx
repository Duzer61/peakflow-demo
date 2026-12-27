import { useEffect, useState, type Dispatch, type FormEvent, type SetStateAction } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import type { ActivityPeriod, AdminAPI, AdminUser, UsersQuery } from "../api/admin";
import constraints from "../api/constraints.json";
import { ADMIN_USERS, AdminError, DateTime, Pager } from "./common";

const sortOptions = {
  created_at: "created", activity_at: "lastActivity", measurements: "measurements",
  measurements_added: "added", role: "role",
} satisfies Partial<Record<NonNullable<UsersQuery["sort"]>, string>>;

type UserListQuery = Required<UsersQuery>;

export const initialUsersQuery: UserListQuery = {
  search: "", sort: "created_at", direction: "desc", page: 1, quota_exempt_only: false,
  period_days: 7,
};

export function UserStats({ user, period }: { user: AdminUser; period?: ActivityPeriod }) {
  const { t, i18n } = useTranslation();
  return <dl className="admin-user-stats">
    <div><dt>{t("admin.created")}</dt><dd><DateTime value={user.created_at} /></dd></div>
    <div><dt>{t("admin.lastActivity")}</dt><dd>
      {user.activity_at ? <DateTime value={user.activity_at} /> : t("admin.noActivityDate")}
    </dd></div>
    <div><dt>{t("admin.measurements")}</dt><dd>{user.measurements.toLocaleString(i18n.language)}</dd></div>
    {period && <div><dt>{t("admin.addedInPeriod", { days: period })}</dt>
      <dd>{user.measurements_added.toLocaleString(i18n.language)}</dd>
    </div>}
  </dl>;
}

export function Users({ api, identity, filters, setFilters }: {
  api: AdminAPI;
  identity: string;
  filters: UserListQuery;
  setFilters: Dispatch<SetStateAction<UserListQuery>>;
}) {
  const { t } = useTranslation();
  const [search, setSearch] = useState(filters.search);
  const result = useQuery({
    queryKey: ["admin", identity, "users", filters],
    queryFn: () => api.users(filters),
  });
  useEffect(() => {
    if (filters.page > 1 && result.data?.users.length === 0) {
      setFilters(current => ({ ...current, page: 1 }));
    }
  }, [filters.page, result.data, setFilters]);

  function find(event: FormEvent) {
    event.preventDefault();
    setFilters(value => ({ ...value, search: search.trim(), page: 1 }));
  }

  return <>
    <div className="admin-filters">
      <form onSubmit={find} className="admin-search">
        <label>{t("admin.search")}
          <input type="search" value={search} onChange={event => setSearch(event.target.value)}
            maxLength={constraints.admin.searchMax} />
        </label>
        <button className="primary" type="submit">{t("admin.find")}</button>
      </form>
      <div className="admin-order">
        <label>{t("admin.sort")}
          <select value={filters.sort} onChange={event => {
            const sort = event.target.value as UserListQuery["sort"];
            setFilters(value => ({ ...value, sort, page: 1 }));
          }}>
            {Object.entries(sortOptions).map(([sort, key]) =>
              <option key={sort} value={sort}>{t(`admin.${key}`)}</option>)}
          </select>
        </label>
        <label>{t("admin.order")}
          <select value={filters.direction} onChange={event => {
            const direction = event.target.value === "asc" ? "asc" : "desc";
            setFilters(value => ({ ...value, direction, page: 1 }));
          }}>
            <option value="desc">{t("admin.descending")}</option>
            <option value="asc">{t("admin.ascending")}</option>
          </select>
        </label>
      </div>
      <label className="admin-checkbox admin-quota-filter">
        <input type="checkbox" checked={filters.quota_exempt_only} onChange={event => {
          const quota_exempt_only = event.target.checked;
          setFilters(value => ({ ...value, quota_exempt_only, page: 1 }));
        }} />
        {t("admin.quotaExemptOnly")}
      </label>
    </div>
    {result.isError ? <AdminError error={result.error} retry={() => void result.refetch()} />
      : !result.data ? <p role="status">{t("loading")}</p>
      : <>
        {!result.data.users.length && <p role="status">{t("admin.noUsers")}</p>}
        <ul className="admin-user-list">
          {result.data.users.map(user => <li key={user.id}>
            <div className="admin-user-summary">
              <Link to={`${ADMIN_USERS}/${user.id}`}>{user.email}</Link>
              <div className="admin-user-badges">
                <span className="admin-badge">{t(user.email_verified ? "admin.confirmed" : "admin.unconfirmed")}</span>
                {user.role !== "user" && <span className={`admin-badge admin-role-${user.role}`}>
                  {t(`admin.roles.${user.role}`)}
                </span>}
              </div>
            </div>
            <UserStats user={user} period={filters.period_days} />
          </li>)}
        </ul>
        <Pager page={filters.page} hasNext={result.data.has_next}
          change={page => setFilters(value => ({ ...value, page }))} />
      </>}
  </>;
}
