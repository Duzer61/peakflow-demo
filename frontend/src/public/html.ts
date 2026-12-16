import { aboutText, type AboutAnswer } from './about-content.ts';
import { chartEn, chartRu } from '../diary/chart-translations.ts';
import {
  brandName, documentTitles, guestText, publicLabels, publicOrigin, publicText,
  rootMetadata, welcomeTitles,
  type PublicLanguage,
} from './content.ts';
import { exampleWeek } from './example-week.ts';
import { sharingMetadata } from './sharing-html.ts';
import { legalPath, legalTitles } from './legal-routes.ts';
import { copyrightHtml } from './footer-html.ts';

export function applicationPage(html: string, atRoot: boolean) {
  if (!atRoot) {
    return html.replace('</head>', `    <title>${documentTitles.ru.diary}</title>
    <meta name="robots" content="noindex, nofollow">
  </head>`);
  }
  return html.replace('</head>', `    <title>${rootMetadata.title}</title>
    <meta name="description" content="${rootMetadata.description}">
    <link rel="canonical" href="${publicOrigin}/">
    ${sharingMetadata('ru', '/')}
  </head>`).replace('<div id="root"></div>', `<div id="root">
      <noscript>
        <main class="panel welcome-fallback">
          <h1>${welcomeTitles.ru}</h1>
          <p>${guestText.ru.description}</p>
          <div class="about-links">
            <a href="/ru/" lang="ru">${publicLabels.ru.about}</a>
            <a href="/en/" lang="en">${publicLabels.en.about}</a>
          </div>
        </main>
        <footer>
          ${copyrightHtml('ru')} · <a href="${legalPath('ru', 'privacy')}">${legalTitles.ru.privacy}</a>
        </footer>
      </noscript>
    </div>`);
}

function exampleSection(language: PublicLanguage) {
  const c = aboutText[language];
  const { amShort, pmShort } = language === 'ru' ? chartRu : chartEn;
  const { featured, featuredZones, days, personalPef } = exampleWeek;
  const dateLocale = language === 'ru' ? 'ru' : 'en-GB';
  const dateFormat = new Intl.DateTimeFormat(dateLocale, { day: 'numeric', month: 'long', timeZone: 'UTC' });
  const periodFormat = new Intl.DateTimeFormat(dateLocale, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
  const [start] = days;
  const end = days.at(-1) ?? start;
  const range = periodFormat.formatRange(new Date(start.date), new Date(end.date)).replace(/[–—]/g, '-');
  const periods = ['am', 'pm'] as const;
  const zoneNames = ['green', 'yellow', 'red'] as const;
  const exactReadings = days.map(day =>
    `${dateFormat.format(new Date(day.date))} - ${c.periods.am} ${day.am} ${c.unit}, ${c.periods.pm} ${day.pm} ${c.unit}.`,
  ).join(' ');
  return `<section id="example" class="about-width about-example" aria-labelledby="example-title">
    <p class="about-demo">${c.demo}</p>
    <div class="about-example-layout">
      <div>
        <h2 id="example-title">${c.recording.heading}</h2>
        <p>${c.recording.text}</p>
      </div>
      <div class="about-record">
        <h3><time datetime="${featured.date}">${dateFormat.format(new Date(featured.date))}</time></h3>
        <dl>
          ${periods.map(period => `<div class="about-reading">
            <dt>${c.periods[period]}</dt>
            <dd><strong>${featured[period]}</strong> ${c.unit}</dd>
            <dd class="about-zone"><span class="about-swatch ${featuredZones[period]}" aria-hidden="true"></span>${c.zones[featuredZones[period]]}</dd>
          </div>`).join('')}
        </dl>
      </div>
    </div>
    <div class="about-trend">
      <h2>${c.chart.heading}</h2>
      <p>${c.chart.text}</p>
      <figure class="about-chart">
        <figcaption id="example-caption"><strong>${range}</strong><span>${c.chart.personalPef} ${personalPef} ${c.unit}</span></figcaption>
        <p class="about-chart-hint">${c.chart.scrollHint}</p>
        <div class="about-chart-viewport" tabindex="0" role="group" aria-labelledby="example-caption">
          <picture>
            <source media="(max-width: 40rem)" srcset="/peakflow-example-${language}-phone.webp 2x" width="675" height="301">
            <img src="/peakflow-example-${language}-desktop.webp" width="758" height="301" loading="lazy"
              alt="${c.chart.alt}" aria-describedby="example-readings">
          </picture>
        </div>
        <p id="example-readings" class="about-visually-hidden">${exactReadings}</p>
        <ul class="about-legend" role="list">
          <li><strong>${amShort}</strong> ${c.periods.am}</li>
          <li><strong>${pmShort}</strong> ${c.periods.pm}</li>
          ${zoneNames.map(zone => `<li><span class="about-swatch ${zone}" aria-hidden="true"></span>${c.zones[zone]}</li>`).join('')}
        </ul>
      </figure>
      <a class="about-zones-link" href="#zones">${c.chart.zonesLink}</a>
    </div>
  </section>`;
}

function faqAnswer(answer: AboutAnswer, open: boolean) {
  const references = answer.references?.map(({ href, language, label }) =>
    `<li><a href="${href}" hreflang="${language}" target="_blank" rel="noopener noreferrer">${label}</a></li>`,
  ).join('');
  const zones = answer.zones?.map(({ range, description }) => `<li><strong>${range}</strong> ${description}</li>`).join('');
  return `<details${open ? ' open' : ''}>
    <summary>${answer.question}</summary>
    <div class="about-answer"${answer.id ? ` id="${answer.id}"` : ''}>
      <p>${answer.text}</p>
      ${references ? `<ul class="public-references" role="list">${references}</ul>` : ''}
      ${zones ? `<ul class="about-zone-guide">${zones}</ul>` : ''}
    </div>
  </details>`;
}

// Только фиксированные тексты продукта: пользовательский ввод в этот HTML не попадает.
export function publicPage(language: PublicLanguage, registrationScript: string) {
  const c = publicText[language];
  const about = aboutText[language];
  const path = `/${language}/` as const;
  const other = language === 'ru' ? 'en' : 'ru';
  const webApplication = JSON.stringify({
    '@context': 'https://schema.org',
    '@type': 'WebApplication',
    name: brandName[language],
    url: `${publicOrigin}${path}`,
    inLanguage: language,
    ...c.webApplication,
  }).replaceAll('<', '\\u003c');

  return `<!doctype html><html lang="${language}"><head>
    <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>${c.title}</title>
    <link rel="icon" href="/favicon.ico" sizes="16x16 32x32 48x48 96x96">
    <link rel="icon" href="/favicon.svg" type="image/svg+xml" sizes="any">
    <meta name="description" content="${c.description}"><meta name="robots" content="noindex, follow">
    <link rel="canonical" href="${publicOrigin}${path}">
    ${sharingMetadata(language, path)}
    <script type="application/ld+json">${webApplication}</script>
    <link rel="alternate" hreflang="ru" href="${publicOrigin}/ru/">
    <link rel="alternate" hreflang="en" href="${publicOrigin}/en/">
    <link rel="alternate" hreflang="x-default" href="${publicOrigin}/ru/">
    <link rel="stylesheet" href="/public.css">
  </head><body class="about-page">
    <header>
      <a class="brand" href="/${language}/">${brandName[language]}</a>
      <nav aria-label="${c.about}">
        <a href="/?language=${language}">${about.app}</a>
        <a href="/${other}/" lang="${other}" hreflang="${other}">${about.language}</a>
      </nav>
    </header>
    <main>
      <section class="about-intro">
        <div class="about-width">
          <h1>${c.heading}</h1>
          <p class="about-lead">${about.intro}</p>
          <div class="about-actions">
            <div class="about-action-group about-account-actions">
              <a class="button primary" href="/?action=login&amp;language=${language}">${about.login}</a>
              <template data-registration-link>
                <a class="button" href="/?action=registration&amp;language=${language}">${about.create}</a>
              </template>
            </div>
            <div class="about-action-group">
              <a class="button" href="#example">${about.exampleLink}</a>
              <a class="button" href="#faq">${about.faqLink ?? about.faqHeading}</a>
            </div>
          </div>
        </div>
      </section>
      ${exampleSection(language)}
      <section class="about-report">
        <div class="about-width about-report-layout">
          <h2>${about.report.heading}</h2>
          <p>${about.report.text}</p>
        </div>
      </section>
      <section id="faq" class="about-width about-faq" aria-labelledby="faq-title">
        <h2 id="faq-title">${about.faqHeading}</h2>
        <div class="about-questions">${about.faq.map((answer, index) => faqAnswer(answer, index === 0)).join('')}</div>
        <p class="about-note">${about.note}</p>
      </section>
    </main>
    <footer>
      ${copyrightHtml(language)} · <a href="${legalPath(language, 'privacy')}">${legalTitles[language].privacy}</a> · <span>${c.appVersion}</span>
    </footer>
    <script type="module" src="/footer-year.js"></script>
    <script type="module" src="${registrationScript}"></script>
  </body></html>`;
}
