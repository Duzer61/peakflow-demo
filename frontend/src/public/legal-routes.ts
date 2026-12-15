export const legalDocuments = ["terms", "privacy", "consent"] as const;
export type LegalDocument = (typeof legalDocuments)[number];
export type LegalLanguage = "ru" | "en";

export const legalTitles: Record<LegalLanguage, Record<LegalDocument, string>> = {
  ru: {
    terms: "Пользовательское соглашение",
    privacy: "Политика конфиденциальности",
    consent: "Согласие на обработку персональных данных",
  },
  en: {
    terms: "Terms of Use",
    privacy: "Privacy Policy",
    consent: "Consent to Personal Data Processing",
  },
};

export function legalPath(language: LegalLanguage, document: LegalDocument) {
  return `/${language}/legal/${document}/`;
}
