import { registrationEnabled } from "../api/registration";

const link = document.querySelector<HTMLTemplateElement>("template[data-registration-link]");
if (link) {
  void registrationEnabled().then(enabled => {
    if (enabled) link.replaceWith(link.content);
  }).catch(() => {
    // При недоступном API ссылка остаётся скрытой, статическая страница доступна.
  });
}
