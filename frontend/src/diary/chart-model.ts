import type { components } from '../api/schema';
import constraints from '../api/constraints.json';
export type S = components['schemas'];
export type Point = S['ChartPoint'];
export type Preference = 'auto' | 'days' | 'months';
export type Appearance = 'lines' | 'bars';
export function rangeDays(start: string, end: string) {
  return (Date.parse(end)-Date.parse(start))/86400000+1;
}
export const minimumMonthDays = constraints.chartDetail.manualMonthsMinDays;
export function activePreference(start: string, end: string, preference: Preference): Preference {
  return preference === 'months' && rangeDays(start,end) < minimumMonthDays ? 'days' : preference;
}
export function resolvedDetail(start: string, end: string, preference: Preference): S['Detail'] {
  const active = activePreference(start,end,preference);
  const days = rangeDays(start,end);
  if (active === 'months' || active === 'auto' && days >= constraints.chartDetail.autoMonthsMinDays)
    return 'months';
  return days <= constraints.chartDetail.separatePeriodsMaxDays ? 'periods' : 'days';
}
export function requestedDetail(start: string, end: string, preference: Preference): S['OverviewRequest']['detail'] {
  return preference === 'auto' ? 'auto' : resolvedDetail(start,end,preference);
}
export function readPreference(): Preference {
  try {
    const value = localStorage.getItem('peakflow.chart');
    return value === 'periods' ? 'days' : value === 'days' || value === 'months' ? value : 'auto';
  } catch { return 'auto'; }
}
export function readAppearance(): Appearance {
  try { return localStorage.getItem('peakflow.chart.appearance') === 'bars' ? 'bars' : 'lines'; }
  catch { return 'lines'; }
}
export function saveAppearance(value: Appearance) {
  try { localStorage.setItem('peakflow.chart.appearance', value); } catch { /* Только UI-предпочтение. */ }
}
export function savePreference(value: Preference) {
  try { localStorage.setItem('peakflow.chart', value); } catch { /* Предпочтение в RAM работает и без storage. */ }
}
export function chartWindow(left: number, width: number, step: number, count: number) {
  return { start: Math.max(0, Math.min(count - 1, Math.floor(left / step) - 2)), end: Math.min(count, Math.ceil((left + width) / step) + 3) };
}
export function formatDay(day: string, language: string, short = false) {
  return new Intl.DateTimeFormat(language, { day: 'numeric', month: short ? 'short' : 'long', ...(short ? {} : {year: 'numeric'}), timeZone: 'UTC' }).format(new Date(`${day}T12:00:00Z`));
}

export function chartGroups(points: Point[], detail: S['Detail']) {
  // Недостаточный месяц тоже содержит исходники. У AM/PM оставляем целый
  // крайний день, чтобы отсутствующий слот не сдвигал пару и подпись даты.
  const first=points.findIndex(point=>point.count>0);
  if(first<0)return {start:0,end:0};
  const size=detail==='periods'?2:1;
  return {start:Math.floor(first/size),end:Math.floor(points.findLastIndex(point=>point.count>0)/size)+1};
}
