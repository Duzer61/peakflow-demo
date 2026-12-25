import packageInfo from '../../package.json' with { type: 'json' };

export const publicOrigin = 'http://127.0.0.1:5173';
export const brandName = { ru: 'ПикДневник', en: 'PikDnevnik' } as const;

export const documentTitles = {
  ru: {
    diary: `${brandName.ru} - дневник пикфлоуметрии`,
    login: `${brandName.ru} - вход в дневник пикфлоуметрии`,
  },
  en: {
    diary: `${brandName.en} - peak flow diary`,
    login: `${brandName.en} - sign in to your peak flow diary`,
  },
};

export const welcomeTitles = {
  ru: `${brandName.ru} - бесплатный дневник пикфлоуметрии`,
  en: `${brandName.en} - free peak flow diary`,
};

export const guestText = {
  ru: {
    description: 'Записывайте утренние и вечерние показания пикфлоуметра, смотрите графики и скачивайте PDF-отчёты.',
    login: 'Войти в дневник',
  },
  en: {
    description: 'Record morning and evening peak flow readings, view charts and download PDF reports.',
    login: 'Sign in to the diary',
  },
};

export const rootMetadata = {
  title: `${documentTitles.ru.diary} онлайн`,
  description: 'Ведите бесплатный дневник пикфлоуметрии при бронхиальной астме. Записывайте ПСВ и симптомы, отслеживайте цветовые зоны и графики, скачивайте PDF-отчёты для врача.',
};

export const publicLabels = {
  ru: {
    about: 'О дневнике',
    registrationClosed: 'Регистрация новых аккаунтов пока закрыта.',
    appVersion: `Версия\u00a0${packageInfo.version}`,
  },
  en: {
    about: 'About the diary',
    registrationClosed: 'New account registration is currently closed.',
    appVersion: `Version\u00a0${packageInfo.version}`,
  },
};

const ruAboutHeading = 'Бесплатный дневник пикфлоуметрии';

export const publicText = {
  ru: {
    ...publicLabels.ru,
    heading: ruAboutHeading,
    title: `${ruAboutHeading} - ${brandName.ru}`,
    description: 'Бесплатный онлайн-дневник пикфлоуметрии. Записывайте утренние и вечерние показания пикфлоуметра (ПСВ), смотрите историю и графики, скачивайте PDF-отчёты.',
    sharing: {
      locale: 'ru_RU',
      description: 'Записывайте утреннюю и вечернюю ПСВ, смотрите графики и скачивайте PDF-отчёты.',
      imageAlt: `${brandName.ru}, подпись «Дневник пикфлоуметрии» и условный график измерений на светло-зелёном фоне.`,
    },
    webApplication: {
      description: `${brandName.ru} - бесплатный дневник пикфлоуметрии для телефона и компьютера. В личном кабинете можно записывать утренние и вечерние показания пикфлоуметра в литрах в минуту, отмечать симптомы и отслеживать изменения пиковой скорости выдоха (ПСВ) по истории, графикам и статистике. За выбранный период можно скачать PDF-отчёт для себя или врача.`,
      featureList: [
        'Запись и исправление утренних и вечерних показаний пикфлоуметра по датам. К измерению можно добавить симптомы и комментарий.',
        'История измерений по датам и графики за неделю, месяц, год или выбранный диапазон. В зависимости от периода доступны отдельные утренние и вечерние показания, средние значения по дням или обзор по месяцам.',
        'Сводка за выбранный период показывает число измерений, среднюю и максимальную ПСВ и регулярность записей.',
        'По желанию можно сравнивать показания с лучшей личной ПСВ или с расчётной ПСВ для взрослых по методике Nunn и Gregg. Дневник показывает процент от выбранного ориентира и соответствующую зелёную, жёлтую или красную зону.',
        'PDF-отчёт с графиком, сводкой и таблицами за выбранный период. Комментарии можно включить по желанию. Отчёт можно сохранить, распечатать или показать врачу.',
      ],
    },
  },
  en: {
    ...publicLabels.en,
    heading: 'Free peak flow diary',
    title: welcomeTitles.en,
    description: 'Free online peak flow diary. Log morning and evening peak flow readings (PEF), review your history and charts, and download PDF reports.',
    sharing: {
      locale: 'en_GB',
      description: 'Record morning and evening peak flow readings, view charts and download PDF reports.',
      imageAlt: `${brandName.en}, the subtitle “Peak flow diary”, and an illustrative line chart on a pale green background.`,
    },
    webApplication: {
      description: `${brandName.en} is a free peak flow diary you can use on a phone or computer. Sign in to record morning and evening peak flow readings in litres per minute, note symptoms, and follow changes in peak expiratory flow (PEF) through your history, charts and statistics. Download a PDF report for a selected period to keep or show your doctor.`,
      featureList: [
        'Record and edit morning and evening peak flow readings by date. Add symptoms and a note to a reading.',
        'Review exact readings by date and view charts for a week, a month, a year or a custom date range. Depending on the period, charts show separate morning and evening readings, daily averages or a monthly overview.',
        'See statistics for the selected period, including the number of readings, average and highest PEF, and how regularly you recorded readings.',
        'Optionally compare readings with your personal best PEF or predicted PEF for adults based on the Nunn and Gregg method. See each result as a percentage of your chosen reference, with green, yellow and red zones.',
        'Download a PDF with a chart, a summary and tables for the selected period. Choose whether to include notes, and save, print or show the report to your doctor.',
      ],
    },
  },
};

export type PublicLanguage = keyof typeof publicText;
