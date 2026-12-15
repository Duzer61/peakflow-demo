import constraints from "../api/constraints.json" with { type: "json" };
import { brandName } from "./content.ts";
import { legalContent, legalPageCopy } from "./legal-content.ts";
import { legalDocuments, legalPath, legalTitles, type LegalDocument, type LegalLanguage } from "./legal-routes.ts";

function escapeText(text: string) {
  return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}

export function legalPage(language: LegalLanguage, document: LegalDocument) {
  const other = language === "ru" ? "en" : "ru";
  const title = escapeText(legalTitles[language][document]);
  const copy = legalPageCopy[language];
  const version = constraints.registrationDocuments[`${document}_version`];
  const body = legalContent[language][document].map(({ heading, paragraphs }) => `
    <section>
      <h2>${escapeText(heading)}</h2>
      ${paragraphs.map(paragraph => `<p>${escapeText(paragraph)}</p>`).join("")}
    </section>`).join("");
  const relatedLinks = legalDocuments.filter(id => id !== document).map(id =>
    `<a href="${legalPath(language, id)}">${escapeText(legalTitles[language][id])}</a>`,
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
<body>
  <header>
    <a class="brand" href="/${language}/">${brandName[language]}</a>
    <a href="${legalPath(other, document)}" lang="${other}">${other === "en" ? "English" : "Русский"}</a>
  </header>
  <main>
    <h1>${title}</h1>
    <p>${copy.draft}</p>
    ${body}
  </main>
  <footer>
    <nav aria-label="${copy.navigation}">${relatedLinks}</nav>
  </footer>
</body>
</html>`;
}
