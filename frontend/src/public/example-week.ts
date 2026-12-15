// Один синтетический набор для карточки, доступного описания и кадров графика.
const featured = { date: '2026-11-04', am: 420, pm: 450 } as const;

export const exampleWeek = {
  personalPef: 540,
  featured,
  featuredZones: { am: 'yellow', pm: 'green' },
  days: [
    { date: '2026-11-02', am: 425, pm: 445 },
    { date: '2026-11-03', am: 430, pm: 450 },
    featured,
    { date: '2026-11-05', am: 435, pm: 455 },
    { date: '2026-11-06', am: 440, pm: 450 },
    { date: '2026-11-07', am: 425, pm: 440 },
    { date: '2026-11-08', am: 435, pm: 455 },
  ],
} as const;
