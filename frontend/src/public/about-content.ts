import { brandName, type PublicLanguage } from './content.ts';

export type AboutReference = { language: PublicLanguage; href: string; label: string };

export type AboutAnswer = {
  question: string;
  text: string;
  id?: 'zones';
  references?: readonly AboutReference[];
  zones?: readonly { range: string; description: string }[];
};

type AboutText = {
  intro: string;
  login: string;
  create: string;
  app: string;
  language: string;
  exampleLink: string;
  demo: string;
  recording: { heading: string; text: string };
  chart: { heading: string; text: string; personalPef: string; alt: string; scrollHint: string; zonesLink: string };
  periods: { am: string; pm: string };
  zones: { green: string; yellow: string; red: string };
  unit: string;
  report: { heading: string; text: string };
  faqHeading: string;
  faqLink?: string;
  faq: readonly AboutAnswer[];
  note: string;
};

const peakFlowGuide = {
  ru: 'https://www.krascmp.ru/2015/05/02/metodika-provedeniya-zanyatij-v-shkole-dlya-patsientov-s-bronhialnoj-astmoj/#:~:text=Использование%20пикфлоуметра',
  en: 'https://www.nhs.uk/tests-and-treatments/peak-flow-test/',
};
const predictedPefSource = 'https://pubmed.ncbi.nlm.nih.gov/2497892/';

export const aboutText: Record<PublicLanguage, AboutText> = {
  ru: {
    intro: 'Записывайте утренние и вечерние показания пикфлоуметра, отмечайте самочувствие и смотрите, как меняются результаты.',
    login: 'Войти',
    create: 'Создать аккаунт',
    app: 'Открыть дневник',
    language: 'English',
    exampleLink: 'Посмотреть пример',
    demo: 'Демонстрационные данные',
    recording: {
      heading: 'Записывайте измерения',
      text: 'Выберите дату, внесите утреннее или вечернее показание. К записи можно добавить симптомы и комментарий.',
    },
    chart: {
      heading: 'Смотрите динамику',
      text: 'На графике за период до двух недель линия соединяет утренние и вечерние замеры по порядку и прерывается только в дни без измерений. В этом примере под каждой точкой указаны число месяца и период замера.',
      personalPef: 'Личная ПСВ',
      alt: 'Недельный график ПСВ: одна линия соединяет чередующиеся точки утренних и вечерних замеров.',
      scrollHint: 'Прокрутите график вправо, чтобы увидеть всю неделю.',
      zonesLink: 'Что означают зоны на графике?',
    },
    periods: { am: 'Утро', pm: 'Вечер' },
    zones: { green: 'Зелёная зона', yellow: 'Жёлтая зона', red: 'Красная зона' },
    unit: 'л/мин',
    report: {
      heading: 'Покажите историю врачу',
      text: 'В личном кабинете можно скачать PDF-отчёт за выбранный период. В нём есть график, сводка и таблицы измерений. Комментарии можно включить по желанию.',
    },
    faqHeading: 'Частые вопросы',
    faq: [
      {
        question: 'Что такое пикфлоуметрия?',
        text: 'При пикфлоуметрии измеряют пиковую скорость выдоха (ПСВ). Для этого быстро и сильно выдыхают в мундштук пикфлоуметра и считывают результат со шкалы или экрана прибора. При бронхиальной астме домашние измерения помогают заметить, если ПСВ опускается ниже ваших обычных значений.',
        references: [
          { language: 'ru', href: peakFlowGuide.ru, label: 'Как пользоваться пикфлоуметром (на русском)' },
          { language: 'en', href: peakFlowGuide.en, label: 'Памятка NHS о пикфлоуметрии (на английском)' },
        ],
      },
      {
        question: 'Что такое ПСВ?',
        text: 'ПСВ - пиковая скорость выдоха. Она показывает, с какой максимальной скоростью вы выдыхаете воздух. Пикфлоуметр измеряет её в литрах в минуту.',
      },
      {
        id: 'zones',
        question: 'Что означают цвета на графике?',
        text: 'Цвет показывает, как измерение соотносится с выбранным ориентиром ПСВ.',
        zones: [
          { range: 'Зелёная - 80% и выше.', description: 'Показание близко к ориентиру или выше него.' },
          { range: 'Жёлтая - от 50% до 80%.', description: 'Снижение до этой зоны может быть ранним признаком ухудшения дыхания.' },
          { range: 'Красная - ниже 50%.', description: 'Показание значительно ниже ориентира. Следуйте плану действий, согласованному с врачом.' },
        ],
      },
      {
        question: 'Можно ли вести дневник без личной ПСВ?',
        text: 'Да. В режиме «Без сравнения» можно записывать показания и видеть их на графике в литрах в минуту. Сравнение можно включить позже в настройках.',
      },
      {
        question: 'Чем личная ПСВ отличается от расчётной?',
        text: 'Лучшую личную ПСВ стоит определить вместе с врачом по измерениям, сделанным тем же пикфлоуметром. Расчётная ПСВ - справочный ориентир для взрослых. Допустимые диапазоны возраста и роста указаны в настройках сравнения.',
        references: [{ language: 'en', href: predictedPefSource, label: 'Методика Nunn и Gregg, BMJ, 1989' }],
      },
      {
        question: 'Можно ли исправить старую запись?',
        text: 'Да. Откройте нужную запись в истории. В ней можно исправить показание, симптомы или комментарий. Запись также можно перенести на другую дату либо с утра на вечер и обратно, если выбранное время свободно.',
      },
      {
        question: 'Кто может посмотреть мои записи?',
        text: `Историю измерений, симптомы и комментарии в сервисе «${brandName.ru}» может просматривать только владелец аккаунта после входа.`,
      },
      {
        question: 'Нужен ли аккаунт и сколько стоит дневник?',
        text: `${brandName.ru} бесплатный. Аккаунт нужен, чтобы сохранять свои измерения и возвращаться к истории.`,
      },
    ],
    note: 'Обсудите результаты измерений с врачом. При ухудшении самочувствия руководствуйтесь индивидуальным планом действий, согласованным с врачом.',
  },
  en: {
    intro: 'Record morning and evening peak flow readings, note how you feel and see how your readings change.',
    login: 'Sign in',
    create: 'Create account',
    app: 'Open diary',
    language: 'Русский',
    exampleLink: 'See an example',
    demo: 'Demonstration data',
    recording: {
      heading: 'Record your readings',
      text: 'Choose a date and enter your morning or evening reading. You can add symptoms and a note to each entry.',
    },
    chart: {
      heading: 'See how your readings change',
      text: 'For periods of up to two weeks, the line connects morning and evening readings in order and breaks only on days with no readings. In this example, each point is labelled with the day of the month and AM or PM.',
      personalPef: 'Personal best PEF',
      alt: 'Weekly peak flow chart with one line connecting alternating morning and evening readings.',
      scrollHint: 'Scroll the chart to the right to see the full week.',
      zonesLink: 'What do the chart zones mean?',
    },
    periods: { am: 'Morning', pm: 'Evening' },
    zones: { green: 'Green zone', yellow: 'Yellow zone', red: 'Red zone' },
    unit: 'L/min',
    report: {
      heading: 'Share your history with your doctor',
      text: 'You can download a PDF report for a selected period from your account. It includes a chart, a summary and tables of your readings. You can choose whether to include notes.',
    },
    faqHeading: 'Frequently asked questions',
    faqLink: 'FAQ',
    faq: [
      {
        question: 'What is peak flow measurement?',
        text: 'A peak flow test measures peak expiratory flow (PEF). You blow quickly and forcefully into the mouthpiece of a peak flow meter and read the result on its scale or display. For people with asthma, readings taken at home can help show when PEF drops below their usual levels.',
        references: [
          { language: 'en', href: peakFlowGuide.en, label: 'NHS guide to peak flow (in English)' },
          { language: 'ru', href: peakFlowGuide.ru, label: 'How to use a peak flow meter (in Russian)' },
        ],
      },
      {
        question: 'What is PEF?',
        text: 'PEF stands for peak expiratory flow. It is the fastest rate at which you breathe out. A peak flow meter measures it in litres per minute.',
      },
      {
        id: 'zones',
        question: 'What do the chart colours mean?',
        text: 'The colour shows how a reading compares with your chosen PEF reference.',
        zones: [
          { range: 'Green - 80% and above.', description: 'The reading is close to or above the reference value.' },
          { range: 'Yellow - 50% to 80%.', description: 'A drop into this zone can be an early sign that your breathing is getting worse.' },
          { range: 'Red - below 50%.', description: 'The reading is well below the reference value. Follow the action plan you agreed with your doctor.' },
        ],
      },
      {
        question: 'Can I keep a diary without a personal best PEF?',
        text: 'Yes. With comparison turned off, you can record readings and see them on the chart in litres per minute. You can turn comparison on later in settings.',
      },
      {
        question: 'How does personal best PEF differ from predicted PEF?',
        text: 'It is best to work out your personal best with your doctor using readings from the same peak flow meter. Predicted PEF is a reference value for adults. The supported age and height ranges are shown in the comparison settings.',
        references: [{ language: 'en', href: predictedPefSource, label: 'Nunn and Gregg method, BMJ, 1989' }],
      },
      {
        question: 'Can I edit an old entry?',
        text: 'Yes. Open the entry in your history to edit the reading, symptoms or note. You can also change the date or switch between morning and evening if the new slot is free.',
      },
      {
        question: 'Who can see my entries?',
        text: `Only the account holder can view their readings, symptoms and notes in ${brandName.en} after signing in.`,
      },
      {
        question: 'Do I need an account and how much does the diary cost?',
        text: `${brandName.en} is free. You need an account to save your readings and view your history.`,
      },
    ],
    note: 'Discuss your readings with your doctor. If you feel worse, follow the individual action plan you agreed with your doctor.',
  },
};
