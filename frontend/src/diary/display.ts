export const DATE_RANGE_SEPARATOR = " - ";
export const UNAVAILABLE_DISPLAY = "-";

// Календарная DATE не должна зависеть от часового пояса браузера.
export function fullDate(value: string, language: string): string {
  return new Intl.DateTimeFormat(language, {
    day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC",
  }).format(new Date(`${value}T12:00:00Z`));
}
