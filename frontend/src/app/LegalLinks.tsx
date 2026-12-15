import { useId } from "react";
import { useTranslation } from "react-i18next";
import {
  legalDocuments,
  legalPath,
  legalTitles,
  type LegalDocument,
} from "../public/legal-routes";

export function LegalLinks({
  documents = legalDocuments,
}: {
  documents?: readonly LegalDocument[];
}) {
  const { i18n, t } = useTranslation();
  const hintId = useId();
  const language = i18n.resolvedLanguage === "en" ? "en" : "ru";
  return (
    <>
      <span id={hintId} hidden>{t("legalNewTab")}</span>
      <ul className="legal-links" role="list">
        {documents.map(document => (
          <li key={document}>
            <a
              href={legalPath(language, document)}
              target="_blank"
              rel="noopener noreferrer"
              aria-describedby={hintId}
            >
              {legalTitles[language][document]}
            </a>
          </li>
        ))}
      </ul>
    </>
  );
}
