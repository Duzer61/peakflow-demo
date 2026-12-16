import { brandName, type PublicLanguage } from "./content.ts";

export function copyrightHtml(language: PublicLanguage) {
  return `<span>©&nbsp;<span data-copyright-year>${new Date().getUTCFullYear()}</span> ${brandName[language]}</span>`;
}
