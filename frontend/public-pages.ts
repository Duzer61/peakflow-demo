import { resolve } from 'node:path';
import type { Plugin } from 'vite';
import packageInfo from './package.json' with { type: 'json' };
import { applicationPage, publicPage } from './src/public/html.ts';
import { legalPage } from './src/public/legal-html.ts';
import { legalDocuments, legalPath, type LegalLanguage } from './src/public/legal-routes.ts';

const publicLanguages: readonly LegalLanguage[] = ['ru', 'en'];
const registrationEntry = 'src/public/registration-link.ts';

function publicRoutes(registrationScript: string) {
  return Object.fromEntries(publicLanguages.flatMap(language => [
    [`/${language}/`, () => publicPage(language, registrationScript)] as const,
    ...legalDocuments.map(document => [legalPath(language, document), () => legalPage(language, document)] as const),
  ]));
}

export function publicPages(): Plugin {
  let buildEntry: string | undefined;
  let registrationChunk: string;
  return {name:'peakflow-public-pages',
    transformIndexHtml(html, {server, originalUrl}) {
      if (!server) return html;
      return applicationPage(html, originalUrl?.split('?')[0] === '/');
    },
    configResolved(config) {
      if (config.command === 'build') buildEntry = resolve(config.root, registrationEntry);
    },
    buildStart() {
      if (buildEntry) registrationChunk = this.emitFile({type: 'chunk', id: buildEntry});
    },
    configureServer(server) {
      const pages = publicRoutes(`/${registrationEntry}`);
      server.middlewares.use((request,response,next)=>{
        const path=request.url?.split('?')[0];
        const render = path && pages[path.endsWith('/') ? path : `${path}/`];
        if(!render)return next();
        response.setHeader('Content-Type','text/html; charset=utf-8');
        response.end(render());
      });
    },
    generateBundle: {
      order: 'post',
      handler(_options, bundle) {
        // Обе оболочки используют одни и те же собранные JS и CSS.
        const index = bundle['index.html'];
        if (index?.type !== 'asset' || typeof index.source !== 'string') {
          this.error('Ожидалась собранная оболочка приложения index.html');
        }
        this.emitFile({type: 'asset', fileName: 'app.html', source: applicationPage(index.source, false)});
        index.source = applicationPage(index.source, true);

        const pages = publicRoutes(`/${this.getFileName(registrationChunk)}`);
        for (const [path, render] of Object.entries(pages)) {
          this.emitFile({type:'asset',fileName:`${path.slice(1)}index.html`,source:render()});
        }
        const revision = process.env.PEAKFLOW_BUILD_SHA || null;
        if (revision !== null && !/^[a-f0-9]{40}$/.test(revision)) {
          this.error('PEAKFLOW_BUILD_SHA must be a full Git SHA');
        }
        this.emitFile({
          type: 'asset',
          fileName: 'build-info.json',
          source: JSON.stringify({ version: packageInfo.version, revision }),
        });
      },
    },
  };
}
