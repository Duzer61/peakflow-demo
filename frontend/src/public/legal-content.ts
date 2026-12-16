import type { LegalDocument, LegalLanguage } from "./legal-routes.ts";

export type LegalPart = string | { strong: string } | { text: string; href: string };

type LegalSection = {
  id?: string;
  heading: string;
  paragraphs: readonly (string | readonly LegalPart[])[];
};

export const legalPageCopy = {
  ru: { version: "Редакция", note: "Документ локальной демонстрации.", navigation: "Документы" },
  en: { version: "Version", note: "Local demonstration document.", navigation: "Documents" },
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
