import { expect, test } from "vitest";
import { legalPage } from "../src/public/legal-html";
import { legalDocuments, legalPath } from "../src/public/legal-routes";

for (const language of ["ru", "en"] as const) {
  test(`Документы демо показывают редакцию и ведут к локальной политике (${language})`, () => {
    const parser = new DOMParser();
    for (const document of legalDocuments) {
      const html = legalPage(language, document);
      const page = parser.parseFromString(html, "text/html");
      expect(page.querySelector("main time")?.textContent).toBe(
        language === "ru" ? "16 декабря 2026 года" : "2026-12-16",
      );
      expect(page.querySelector("main")?.textContent).toContain(
        language === "ru" ? "Документ локальной демонстрации." : "Local demonstration document.",
      );
      expect(page.querySelector(`footer a[href="${legalPath(language, "privacy")}"]`)).not.toBeNull();
      expect(page.querySelector("footer [data-copyright-year]")?.textContent).toBe(
        String(new Date().getUTCFullYear()),
      );
    }
  });
}
