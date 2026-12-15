import { useEffect, useRef, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { LanguageButton } from "../app/LanguageButton";
export function Modal({ title, suspended, disabled, close, children }: {
  title: string;
  suspended: boolean;
  disabled: boolean;
  close: () => void;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const { t } = useTranslation();
  useEffect(() => {
    const element = dialog.current;
    if (!element)
      return;
    if (suspended)
      element.close();
    else if (!element.open)
      element.showModal();
  }, [suspended]);
  return <dialog ref={dialog} className="diary-dialog" aria-label={title} onCancel={event => {
      event.preventDefault();
      if (!disabled && (dialog.current?.querySelector("form")?.getAttribute("data-dirty") !== "true" || window.confirm(t("unsaved"))))
        close();
    }}><div className="diary-heading"><h2>{title}</h2><LanguageButton /></div>{children}</dialog>;
}
