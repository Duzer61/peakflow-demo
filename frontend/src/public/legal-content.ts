import type { LegalDocument, LegalLanguage } from "./legal-routes.ts";

type LegalSection = {
  heading: string;
  paragraphs: readonly string[];
};

export const legalPageCopy = {
  ru: { draft: "Документ локальной демонстрации.", navigation: "Документы" },
  en: { draft: "Local demonstration document.", navigation: "Documents" },
};

export const legalContent: Record<LegalLanguage, Record<LegalDocument, readonly LegalSection[]>> = {
  ru: {
    terms: [{ heading: "Использование", paragraphs: ["Дневник предназначен для демонстрации. Вводите вымышленные данные."] }],
    privacy: [{ heading: "Хранение записей", paragraphs: ["Записи и тестовые письма сохраняются в локальных сервисах на вашем компьютере."] }],
    consent: [{ heading: "Тестовый сценарий", paragraphs: ["Эта страница нужна для прохождения демонстрационной регистрации на вымышленных данных."] }],
  },
  en: {
    terms: [{ heading: "Use", paragraphs: ["This diary is a demonstration. Enter fictional data."] }],
    privacy: [{ heading: "Storage", paragraphs: ["Entries and test email are stored in local services on your computer."] }],
    consent: [{ heading: "Test flow", paragraphs: ["This page supports demonstration registration with fictional data."] }],
  },
};
