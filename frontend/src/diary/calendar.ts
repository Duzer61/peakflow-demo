import constraints from '../api/constraints.json';

export const PERIOD_PRESETS = ['seven', 'fourteen', 'thirty', 'year'] as const;
export type RelativePeriodPreset = typeof PERIOD_PRESETS[number];
const ROLLING_PERIOD_DAYS: Record<Exclude<RelativePeriodPreset, 'year'>, number> = {
  seven: 7,
  fourteen: 14,
  thirty: 30,
};

// DATE остаётся календарной строкой; UTC используется только для арифметики компонентов.
export function shift(day: string, amount: number) {
  const date = new Date(`${day}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + amount);
  return date.toISOString().slice(0, 10);
}
export function adjacentPeriod(range: {start: string; end: string}, direction: -1 | 1, today: string) {
  const length = (Date.parse(range.end) - Date.parse(range.start)) / 86400000 + 1;
  if (!Number.isInteger(length) || length < 1) return null;
  const start = shift(range.start, direction * length), end = shift(range.end, direction * length);
  return start < constraints.measurementDate.min || end > today || Date.parse(end) > rangeEndLimit(start)
    ? null : { start, end };
}
export function rangeEndLimit(start: string) {
  const anniversary = new Date(Date.parse(start));
  // UTC-компоненты автоматически переносят 29 февраля на 1 марта через пять лет.
  anniversary.setUTCFullYear(anniversary.getUTCFullYear() + constraints.rangeCalendarYears);
  return anniversary.setUTCDate(anniversary.getUTCDate() - 1);
}
export function relative(day: string, preset: RelativePeriodPreset) {
  if (preset !== "year")
    return { start: shift(day, 1 - ROLLING_PERIOD_DAYS[preset]), end: day };
  const date = new Date(`${day}T12:00:00Z`);
  date.setUTCDate(1);
  date.setUTCMonth(date.getUTCMonth() - 11);
  return { start: date.toISOString().slice(0, 10), end: day };
}
export function midnightDelay(zone: string, now = Date.now()) {
  const formatter = new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" });
  const current = formatter.format(now);
  let left = now, right = now + 36 * 3600000;
  // Ищем смену календарной даты, а не прибавляем 24 часа: DST меняет длину суток.
  while (right - left > 1000) {
    const middle = Math.floor((left + right) / 2);
    if (formatter.format(middle) === current)
      left = middle;
    else
      right = middle;
  }
  return Math.max(1000, right - now);
}
