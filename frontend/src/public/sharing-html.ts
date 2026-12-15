import { brandName, publicOrigin, publicText, welcomeTitles, type PublicLanguage } from './content.ts';

const shareImage = {
  type: 'image/jpeg',
  width: 1200,
  height: 630,
};

function escapeAttribute(text: string) {
  return text.replaceAll('&', '&amp;').replaceAll('"', '&quot;').replaceAll('<', '&lt;');
}

export function sharingMetadata(language: PublicLanguage, path: '/' | '/ru/' | '/en/') {
  const page = publicText[language];
  const properties = {
    'og:type': 'website',
    'og:site_name': brandName[language],
    'og:title': path === '/' ? welcomeTitles[language] : page.title,
    'og:description': page.sharing.description,
    'og:url': `${publicOrigin}${path}`,
    'og:locale': page.sharing.locale,
    'og:image': `${publicOrigin}/pikdnevnik-share-${language}.jpg`,
    'og:image:type': shareImage.type,
    'og:image:width': String(shareImage.width),
    'og:image:height': String(shareImage.height),
    'og:image:alt': page.sharing.imageAlt,
  };
  const tags = Object.entries(properties).map(([property, content]) =>
    `<meta property="${property}" content="${escapeAttribute(content)}">`,
  );
  return [...tags, '<meta name="twitter:card" content="summary_large_image">'].join('\n    ');
}
