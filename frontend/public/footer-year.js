// Обновляем год при открытии страницы из уже собранного статического HTML.
const year = String(new Date().getUTCFullYear());
for (const label of document.querySelectorAll("[data-copyright-year]")) {
  label.textContent = year;
}
