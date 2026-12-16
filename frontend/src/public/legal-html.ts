import constraints from "../api/constraints.json" with { type: "json" };
import { brandName } from "./content.ts";
import { legalContent, legalPageCopy, type LegalPart } from "./legal-content.ts";
import { legalDocuments, legalPath, legalTitles, type LegalDocument, type LegalLanguage } from "./legal-routes.ts";
import { copyrightHtml } from "./footer-html.ts";

const russianEditionDate = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "UTC",
});

function escapeText(text: string) {
  return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
}

function renderPart(part: LegalPart) {
  if (typeof part === "string") return escapeText(part);
  if ("strong" in part) return `<strong>${escapeText(part.strong)}</strong>`;
  return `<a href="${escapeText(part.href)}">${escapeText(part.text)}</a>`;
}

export function legalPage(language: LegalLanguage, document: LegalDocument) {
  const other = language === "ru" ? "en" : "ru";
  const title = escapeText(legalTitles[language][document]);
  const copy = legalPageCopy[language];
  const version = constraints.registrationDocuments[`${document}_version`];
  const edition = language === "ru"
    ? russianEditionDate.format(new Date(version)).replace(/\sг\.$/u, " года")
    : version;
  const body = legalContent[language][document].map(({ id, heading, paragraphs }) => `
    <section${id ? ` id="${id}"` : ""}>
      <h2>${escapeText(heading)}</h2>
      ${paragraphs.map(paragraph => {
        const text = typeof paragraph === "string" ? escapeText(paragraph) : paragraph.map(renderPart).join("");
        return `<p>${text}</p>`;
      }).join("")}
    </section>`).join("");
  const relatedLinks = legalDocuments.filter(id => id !== document || id === "privacy").map(id =>
    `<a href="${legalPath(language, id)}"${id === document ? ' aria-current="page"' : ""}>${escapeText(legalTitles[language][id])}</a>`,
  ).join("");

  return `<!doctype html>
<html lang="${language}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>${title} - ${brandName[language]}</title>
  <meta name="document-version" content="${escapeText(version)}">
  <meta name="robots" content="noindex, follow">
  <link rel="icon" href="/favicon.ico" sizes="16x16 32x32 48x48 96x96">
  <link rel="icon" href="/favicon.svg" type="image/svg+xml" sizes="any">
  <link rel="stylesheet" href="/public.css">
  <link rel="alternate" hreflang="${other}" href="${legalPath(other, document)}">
</head>
<body class="legal-page">
  <header>
    <a class="brand" href="/${language}/">${brandName[language]}</a>
    <a href="${legalPath(other, document)}" lang="${other}">${other === "en" ? "English" : "Русский"}</a>
  </header>
  <main>
    <h1>${title}</h1>
    <p class="legal-edition">${copy.version} <time datetime="${escapeText(version)}">${escapeText(edition)}</time></p>
    <p>${copy.note}</p>
    ${body}
  </main>
  <footer>
    <p>${copyrightHtml(language)}</p>
    <nav aria-label="${copy.navigation}">${relatedLinks}</nav>
  </footer>
  <script type="module" src="/footer-year.js"></script>
</body>
</html>`;
}
