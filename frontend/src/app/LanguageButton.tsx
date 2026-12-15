import { useTranslation } from 'react-i18next';
export function LanguageButton() {
  const {i18n}=useTranslation();
  return <button className="language" type="button" onClick={()=>{
    const language=i18n.language==='en'?'ru':'en';
    void i18n.changeLanguage(language);
    document.documentElement.lang=language;
    try {localStorage.setItem('peakflow.language',language);} catch { /* Язык остаётся в текущей вкладке. */ }
  }}>RU / EN</button>;
}
