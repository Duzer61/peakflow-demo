import { expect, test } from 'vitest';
import { requestedDetail, resolvedDetail, readPreference, savePreference, chartWindow } from '../src/diary/chart-model';

test('матрица 1/7/8/10/11/14/15/30/31/90/91: обычные дни и временные месяцы', async () => {
  const {shift}=await import('../src/diary/calendar');
  for(const length of [1,7,8,10,11,14,15,30,31,90,91,1826]) {
    const end=shift('2020-01-01',length-1);
    expect(resolvedDetail('2020-01-01',end,'auto')).toBe(length<=14?'periods':length>=91?'months':'days');
    expect(requestedDetail('2020-01-01',end,'days')).toBe(length<=14?'periods':'days');
    expect(requestedDetail('2020-01-01',end,'months')).toBe(length<=14?'periods':length<=30?'days':'months');
  }
});
test('старое periods становится предпочтением days, неизвестное — auto',()=>{
  localStorage.setItem('peakflow.chart','periods');
  expect(readPreference()).toBe('days');
  localStorage.removeItem('peakflow.chart');
});
test('только предпочтение вида сохраняется и переживает недельный диапазон', () => {
  localStorage.removeItem('peakflow.chart');
  expect(readPreference()).toBe('auto');
  savePreference('months');
  requestedDetail('2026-10-01', '2026-10-07', readPreference());
  expect(readPreference()).toBe('months');
  expect(localStorage.getItem('peakflow.chart')).toBe('months');
  localStorage.setItem('peakflow.chart', 'invalid');
  expect(readPreference()).toBe('auto');
  localStorage.removeItem('peakflow.chart');
});
test('пятилетняя линия отрисовывает окно с соседями и сохраняет крайние точки', () => {
  expect(chartWindow(3000, 300, 30, 1827)).toEqual({start: 98, end: 113});
  expect(chartWindow(0, 300, 30, 1827).start).toBe(0);
  expect(chartWindow(55000, 300, 30, 1827).end).toBe(1827);
});

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { Chart, MonthlySummary } from '../src/diary/Chart';
import type { Point, S } from '../src/diary/chart-model';
import i18n from '../src/locales';
export const comparison: S['ComparisonValue'] = {basis:null,basis_display:null,mode:null,method_version:null,percent:null,percent_display:null,unavailable:'not_configured',zone:null};
export function point(start: string, pef: number | null, period: 'am'|'pm'|null = null): Point {
  return {start,end:start,period,pef,count:pef === null?0:1,mean:{value:pef,display:pef},comparison,
    coverage:{count:pef===null?0:1,expected:2,percent:pef===null?0:50,display:pef===null?'0%':'50%',sufficient:pef!==null},
    am:pef===null?null:{pef,comparison},pm:null,red_count:0,yellow_count:0,green_count:0,without_comparison_count:pef===null?0:1,shares:[]};
}
export function overview(detail:S['Detail'],points:Point[]):S['Overview'] {
  return {detail,points,comparison,has_earlier_measurements:false,zone_bands:[],context:{measurements_revision:1,comparison_revision:1,calculation_version:'synthetic',basis_id:'synthetic-basis',range:{start:'2026-10-01',end:'2026-10-03',timezone:'UTC'}},
    local:{today:'2026-10-30',server_time:'2026-10-30T12:00:00Z',timezone:'UTC'},history:{days:[],next_cursor:null,context:{measurements_revision:1,comparison_revision:1,calculation_version:'synthetic',basis_id:'synthetic-basis',range:{start:'2026-10-01',end:'2026-10-03',timezone:'UTC'}}},
    statistics:{am_mean:null,pm_mean:null,average:null,average_pef:null,average_am:null,average_pm:null,maximum_pef:null,complete_days:0,expected_slots:4,measurement_count:1,
    coverage_percent:25,coverage:null,red_count:0,yellow_count:0,green_count:0,without_comparison_count:1}};
}
test('дневная точка без сравнения остаётся доступной, пропуск не превращается в ноль', async () => {
  await i18n.changeLanguage('ru');
  const selected=vi.fn();
  const {container}=render(<Chart overview={overview('days',[point('2026-10-01',480),point('2026-10-02',null),point('2026-10-03',500)])} selected={selected} onPosition={()=>{}}/>);
  const marks=screen.getAllByRole('button',{name:/480|500/});
  expect(marks).toHaveLength(2);
  await userEvent.click(marks[0]!);
  expect(selected).toHaveBeenCalledWith(expect.objectContaining({pef:480}),0);
  expect(container.querySelectorAll('[data-missing="true"]')).toHaveLength(2);
  expect(marks[0]?.querySelector('[data-day-part=am]')).toHaveAttribute('fill',expect.stringMatching(/-none\)/));
  expect(marks[0]?.querySelector('[data-day-part=pm]')).toHaveAttribute('fill','white');
  expect(container.querySelector('[data-series="days"]')?.getAttribute('d')?.match(/M/g)).toHaveLength(2);
});

test('дневные круги показывают общий цвет или разные цвета утра и вечера',()=>{
  const green={pef:600,comparison:{...comparison,zone:'green' as const}};
  const yellow={pef:400,comparison:{...comparison,zone:'yellow' as const}};
  const values=[
    {...point('2026-10-01',600),am:green,pm:green,count:2},
    {...point('2026-10-02',500),am:green,pm:yellow,count:2},
    {...point('2026-10-03',400),am:null,pm:yellow},
  ];
  render(<Chart overview={overview('days',values)} selected={()=>{}} onPosition={()=>{}}/>);
  const [uniform,mixed,evening]=screen.getAllByRole('button',{name:/400|500|600/});
  expect(uniform?.querySelector('circle')).toHaveAttribute('fill','#76a891');
  expect(uniform?.querySelectorAll('path')).toHaveLength(0);
  expect(mixed?.querySelectorAll('circle')).toHaveLength(1);
  expect(mixed?.querySelector('path[data-day-part=am]')).toHaveAttribute('fill','#76a891');
  expect(mixed?.querySelector('path[data-day-part=pm]')).toHaveAttribute('fill','#e4bd62');
  expect(evening?.querySelector('path[data-day-part=am]')).toHaveAttribute('fill','white');
  expect(evening?.querySelector('path[data-day-part=pm]')).toHaveAttribute('fill','#e4bd62');
  expect(evening?.querySelector('[data-missing="true"]')).toBeInTheDocument();
});

test('пустой и недостаточный месяцы без столбцов, численные доли и точные границы доступны', async () => {
  await i18n.changeLanguage('ru');
  const insufficient={...point('2026-02-15',null),end:'2026-02-28',count:1,shares:[{zone:null,count:1,fraction:1,display:'100%'}],coverage:{count:1,expected:28,percent:3.57,display:'4%',sufficient:false}};
  const selected=vi.fn();
  const data=overview('months',[point('2026-01-01',null),insufficient]);
  const {container}=render(<><Chart overview={data} selected={selected} onPosition={()=>{}}/>
    <MonthlySummary points={data.points} selected={selected}/></>);
  expect(container.querySelectorAll('[data-month-bar]')).toHaveLength(0);
  const strips=container.querySelectorAll('[data-month-zone-strip]');
  expect(strips).toHaveLength(1);
  expect(strips[0]?.querySelector('rect')).toHaveAttribute('fill',expect.stringMatching(/-none\)/));
  expect(container.querySelector('[data-series=months]')).toHaveAttribute('d','');
  expect(screen.getByText(/Недостаточно измерений/)).toBeVisible();
  expect(screen.getByText(/100%/)).toBeVisible();
  await userEvent.click(screen.getAllByRole('button',{name:/Открыть дни/})[1]!);
  expect(selected).toHaveBeenCalledWith(expect.objectContaining({start:'2026-02-15',end:'2026-02-28'}),1);
});

test('одна линия соединяет замеры через пропущенный вечер, сохраняя интервалы',async()=>{
  await i18n.changeLanguage('ru');
  const evening=(date:string,pef:number)=>({...point(date,pef,'pm'),am:null,pm:{pef,comparison}});
  const values=[point('2026-10-01',400,'am'),evening('2026-10-01',410),
    point('2026-10-02',420,'am'),point('2026-10-02',null,'pm'),
    point('2026-10-03',430,'am'),evening('2026-10-03',440)];
  const selected=vi.fn();
  const {container}=render(<Chart overview={overview('periods',values)} selected={selected} onPosition={()=>{}}/>);
  const series=Array.from(container.querySelectorAll('[data-series]'));
  expect(series).toHaveLength(1);
  expect(series[0]?.getAttribute('d')?.match(/[ML]/g)).toEqual(['M','L','L','L','L']);
  const marks=screen.getAllByRole('button',{name:/Утро|Вечер/i});
  const positions=marks.map(mark=>Number(mark.querySelector('circle')?.getAttribute('cx')??NaN));
  const slot=positions[1]!-positions[0]!;
  expect(slot).toBeGreaterThan(0);
  expect(positions[2]!-positions[1]!).toBeCloseTo(slot);
  expect(positions[3]!-positions[2]!).toBeCloseTo(2*slot);
  expect(positions[4]!-positions[3]!).toBeCloseTo(slot);
  expect([...container.querySelectorAll('.chart-date')].map(date=>date.textContent))
    .toEqual(['01 У','01 В','02 У','02 В','03 У','03 В']);
  const guides=[...container.querySelectorAll('.chart-grid-vertical')];
  expect(guides.map(line=>line.getAttribute('x1'))).toEqual(
    [...container.querySelectorAll('.chart-date')].map(date=>date.getAttribute('x'))
  );
  expect(Number(guides[0]!.getAttribute('y2'))-Number(guides[0]!.getAttribute('y1'))).toBe(288);
  await userEvent.click(marks[4]!);
  expect(selected).toHaveBeenCalledWith(values[5],5);
});

test('линия соединяет неполные дни и прерывается только на полностью пустом дне',()=>{
  const values=[
    point('2026-10-01',400,'am'),point('2026-10-01',null,'pm'),
    point('2026-10-02',null,'am'),point('2026-10-02',450,'pm'),
    point('2026-10-03',null,'am'),point('2026-10-03',null,'pm'),
    point('2026-10-04',410,'am'),point('2026-10-04',440,'pm'),
  ];
  const {container}=render(<Chart overview={overview('periods',values)} selected={()=>{}} onPosition={()=>{}}/>);
  const series=container.querySelector('[data-series=periods]')!;
  expect(series.getAttribute('d')?.match(/[ML]/g)).toEqual(['M','L','M','L']);
  expect(series).not.toHaveAttribute('stroke-dasharray');
  expect(container.querySelectorAll('.chart-marker')).toHaveLength(4);
});

test('при прокрутке видны только целые подписи даты и периода',async()=>{
  await i18n.changeLanguage('en');
  const client=vi.spyOn(HTMLElement.prototype,'clientWidth','get').mockReturnValue(297);
  try {
    const {container}=render(<Chart overview={overview('periods',twoWeeks())} selected={()=>{}} onPosition={()=>{}}/>);
    expect(screen.getByRole('button',{name:'Scroll left'})).toBeEnabled();
    const dates=[...container.querySelectorAll('.chart-date')].map(label=>label.textContent);
    expect(dates).not.toContain('08 PM');
    expect(dates).toContain('10 AM');
    expect(dates).toContain('14 PM');
    expect(container.querySelector('.chart-hit')).toHaveAttribute('width','26');
  } finally {client.mockRestore();}
});

function twoWeeks() {
  return Array.from({length:28},(_,index)=>{
    const day=String(Math.floor(index/2)+1).padStart(2,'0');
    return point(`2026-12-${day}`,400,index%2?'pm':'am');
  });
}

test.each([
  ['ru', 912, '01 У', '14 В', false],
  ['en', 912, '01 AM', '14 PM', false],
  ['ru', 560, '01 У', '14 В', true],
] as const)('две недели с полными подписями замеров (%s, %i px)',async(language,width,first,last,scaled)=>{
  await i18n.changeLanguage(language);
  const client=vi.spyOn(HTMLElement.prototype,'clientWidth','get').mockReturnValue(width);
  try {
    const {container}=render(<Chart overview={overview('periods',twoWeeks())} selected={()=>{}} onPosition={()=>{}}/>);
    const dates=[...container.querySelectorAll('.chart-date')];
    expect(dates).toHaveLength(28);
    expect(dates[0]?.textContent).toBe(first);
    expect(dates.at(-1)?.textContent).toBe(last);
    const scale=Number.parseFloat(dates[0]!.querySelector('tspan')!.getAttribute('font-size')!);
    if(scaled){
      expect(scale).toBeLessThan(1);
      expect(scale).toBeGreaterThanOrEqual(0.8);
    }else{
      expect(scale).toBe(1);
    }
  } finally {client.mockRestore();}
});

test('две недели целиком помещаются на десктопе с отдельными доступными замерами',async()=>{
  await i18n.changeLanguage('en');
  const client=vi.spyOn(HTMLElement.prototype,'clientWidth','get').mockReturnValue(560);
  try {
    const {container}=render(<Chart overview={overview('periods',twoWeeks())} selected={()=>{}} onPosition={()=>{}}/>);
    expect(screen.queryByRole('button',{name:'Scroll left'})).not.toBeInTheDocument();
    expect(screen.getAllByRole('button',{name:/Morning|Evening/})).toHaveLength(28);
    const dates=[...container.querySelectorAll('.chart-date')];
    const guides=[...container.querySelectorAll('.chart-grid-vertical')];
    expect(dates.map(label=>label.textContent))
      .toEqual(Array.from({length:14},(_,index)=>`A ${String(index+1).padStart(2,'0')} P`));
    expect(guides).toHaveLength(28);
    expect(new Set(dates.map(label=>label.getAttribute('y'))).size).toBe(1);
    for(const [index,date] of dates.entries()){
      const morning=guides[index*2]!;
      const evening=guides[index*2+1]!;
      expect(Number(date.getAttribute('x'))).toBeCloseTo(
        (Number(morning.getAttribute('x1'))+Number(evening.getAttribute('x1')))/2
      );
    }
  } finally {client.mockRestore();}
});

test('две линии сохраняют независимые разрывы и форму маркеров',async()=>{
  await i18n.changeLanguage('en');
  const pm=(date:string,value:number|null)=>({...point(date,value,'pm'),am:null,pm:value===null?null:{pef:value,comparison}});
  const {container}=render(<Chart overview={overview('periods',[point('2026-10-01',400,'am'),pm('2026-10-01',410),point('2026-10-02',null,'am'),pm('2026-10-02',420),point('2026-10-03',430,'am'),pm('2026-10-03',null)])} periodLineStyle="separate" selected={()=>{}} onPosition={()=>{}}/>);
  expect(container.querySelector('[data-series=am]')?.getAttribute('d')?.match(/M/g)).toHaveLength(2);
  expect(container.querySelector('[data-series=pm]')?.getAttribute('d')?.match(/M/g)).toHaveLength(1);
  expect(container.querySelector('[data-series=pm]')).toHaveAttribute('stroke-dasharray','5 4');
  const marks=container.querySelectorAll('.chart-point[role=button]');
  expect(marks).toHaveLength(4);
  expect(marks[0]?.querySelector('circle')).not.toBeNull();
  expect(marks[1]?.querySelector('rect[width="10"]')).not.toBeNull();
});

test('длинная линия сохраняет фокус вне окна и не создаёт тысячи SVG-узлов',async()=>{
  const {fireEvent}=await import('@testing-library/react');
  const {shift}=await import('../src/diary/calendar');
  await i18n.changeLanguage('en');
  const points=Array.from({length:1827},(_,index)=>point(shift('2020-02-29',index),400));
  const {container}=render(<Chart overview={overview('days',points)} selected={()=>{}} onPosition={()=>{}}/>);
  expect(container.querySelectorAll('.chart-point').length).toBeLessThan(40);
  const active=container.querySelector<SVGGElement>('.chart-point[tabindex="0"]')!;
  active.focus();
  const viewport=container.querySelector<HTMLDivElement>('.chart-viewport')!;
  viewport.scrollLeft=30000;
  fireEvent.scroll(viewport);
  expect(active).toBeInTheDocument();
  expect(document.activeElement).toBe(active);
  expect(container.querySelectorAll('.chart-point').length).toBeLessThan(40);
  fireEvent.keyDown(active,{key:'Home'});
  expect(document.activeElement).toHaveAttribute('aria-label',expect.stringMatching(/February 29, 2020/));
});

test('сужение окна сохраняет открытый конец длинного графика',async()=>{
  const {act}=await import('@testing-library/react');
  let resize=()=>{};
  vi.stubGlobal('ResizeObserver',class {constructor(callback:()=>void){resize=callback;} observe(){} disconnect(){}});
  const client=vi.spyOn(HTMLElement.prototype,'clientWidth','get').mockReturnValue(800);
  const total=vi.spyOn(HTMLElement.prototype,'scrollWidth','get').mockReturnValue(2724);
  try {
    const {container}=render(<Chart overview={overview('days',Array.from({length:90},()=>point('2026-10-01',400)))} selected={()=>{}} onPosition={()=>{}}/>);
    const viewport=container.querySelector<HTMLDivElement>('.chart-viewport')!;
    expect(viewport.scrollLeft).toBe(1924);
    client.mockReturnValue(300);
    act(()=>resize());
    expect(viewport.scrollLeft).toBe(2424);
  } finally {client.mockRestore();total.mockRestore();vi.unstubAllGlobals();}
});

test('единственный день сохраняет клавиатурный доступ без прокрутки пустых краёв',async()=>{
  await i18n.changeLanguage('en');
  const values=Array.from({length:90},(_,i)=>point('2026-10-01',i===89?400:null));
  const {container}=render(<Chart overview={overview('days',values)} selected={()=>{}} onPosition={()=>{}}/>);
  const {fireEvent}=await import('@testing-library/react');
  const viewport=container.querySelector<HTMLDivElement>('.chart-viewport')!;
  viewport.scrollLeft=0; fireEvent.scroll(viewport);
  expect(container.querySelectorAll('.chart-point[role=button][tabindex="0"]')).toHaveLength(1);
  expect(container.querySelector('.chart-navigation')).toBeNull();
});

test('недельные столбики показывают исходные AM/PM и сохраняют пустые слоты',async()=>{
  await i18n.changeLanguage('en');
  const pm={...point('2026-10-01',410,'pm'),am:null,pm:{pef:410,comparison}};
  const data=overview('periods',[point('2026-10-01',400,'am'),pm,point('2026-10-02',null,'am'),{...point('2026-10-02',420,'pm'),am:null,pm:{pef:420,comparison}}]);
  const selected=vi.fn();
  const {container}=render(<Chart overview={data} appearance="bars" selected={selected} onPosition={()=>{}}/>);
  expect(container.querySelectorAll('[data-sample-bar]')).toHaveLength(3);
  expect(container.querySelector('[data-series]')).toBeNull();
  expect(screen.queryByRole('button',{name:'Earlier'})).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole('button',{name:/Evening.*410/}));
  expect(selected).toHaveBeenCalledWith(expect.objectContaining({period:'pm',pef:410}),1);
});

test('линейный фон использует готовые интервалы, пояснение появляется только без цветных полос',async()=>{
  await i18n.changeLanguage('ru');
  const data=overview('days',[point('2026-10-01',480),point('2026-10-02',null),point('2026-10-03',500)]);
  const neutralBand={start:'2026-10-03',end:'2026-10-03',red_upper:null,green_lower:null,unavailable:'parameters_missing'} as const;
  data.zone_bands=[{start:'2026-10-01',end:'2026-10-01',red_upper:250,green_lower:400,unavailable:null},
    {start:'2026-10-02',end:'2026-10-02',red_upper:300,green_lower:480,unavailable:null},
    neutralBand];
  const {container,rerender}=render(<Chart overview={data} selected={()=>{}} onPosition={()=>{}}/>);
  expect(container.querySelectorAll('[data-zone-band]')).toHaveLength(3);
  const greens=container.querySelectorAll('[data-zone=green]');
  expect(greens).toHaveLength(2);
  expect(greens[0]?.getAttribute('height')).not.toBe(greens[1]?.getAttribute('height'));
  const missingZones="Цветовые зоны не показаны, потому что нет значения ПСВ для сравнения.";
  expect(screen.queryByText(missingZones)).not.toBeInTheDocument();
  expect(screen.queryByText(/^Фон:/)).not.toBeInTheDocument();

  const withoutComparison={...data,zone_bands:[{...neutralBand,start:'2026-10-01'}]};
  rerender(<Chart overview={withoutComparison} selected={()=>{}} onPosition={()=>{}}/>);
  expect(screen.getByText(missingZones)).toBeVisible();
  expect(container.querySelector('[data-zone=green]')).toBeNull();

  rerender(<Chart overview={withoutComparison} appearance="bars" selected={()=>{}} onPosition={()=>{}}/>);
  expect(container.querySelector('[data-zone-band]')).toBeNull();
  expect(screen.queryByText(missingZones)).not.toBeInTheDocument();
});

test('сводка показывает одну основу согласованного обзора',async()=>{
  const {ComparisonSummary}=await import('../src/diary/ComparisonSummary');
  await i18n.changeLanguage('ru');
  const value={...comparison,basis:540,basis_display:'540',mode:'personal' as const};
  render(<ComparisonSummary value={value}/>);
  expect(screen.getByText('Лучшая личная ПСВ: 540 л/мин')).toBeVisible();
});

test.each(['days','periods'] as const)('стрелки %s перемещают одинаково почти на окно и ограничиваются краями', async(detail)=>{
  const {fireEvent}=await import('@testing-library/react');
  await i18n.changeLanguage('en');
  const client=vi.spyOn(HTMLElement.prototype,'clientWidth','get').mockReturnValue(300);
  const total=vi.spyOn(HTMLElement.prototype,'scrollWidth','get').mockReturnValue(2724);
  try {
    const values=detail==='periods'?Array.from({length:20},(_,i)=>point('2026-10-01',400,i%2?'pm':'am')):Array.from({length:90},()=>point('2026-10-01',400));
    const {container}=render(<Chart overview={overview(detail,values)} selected={()=>{}} onPosition={()=>{}}/>);
    const viewport=container.querySelector<HTMLDivElement>('.chart-viewport')!;
    const start=detail==='days'?900:25;
    viewport.scrollLeft=start;fireEvent.scroll(viewport);
    await userEvent.click(screen.getByRole('button',{name:'Scroll right'}));
    expect(viewport.scrollLeft-start).toBe(detail==='days'?270:208);
    await userEvent.click(screen.getByRole('button',{name:'Scroll left'}));
    expect(viewport.scrollLeft).toBe(start);
    viewport.scrollLeft=10;fireEvent.scroll(viewport);
    await userEvent.click(screen.getByRole('button',{name:'Scroll left'}));
    expect(viewport.scrollLeft).toBe(0);
    expect(screen.getByRole('button',{name:'Scroll left'})).toBeDisabled();
  } finally {client.mockRestore();total.mockRestore();}
});
test('AM/PM сохраняют ширину и позицию в дне при отсутствии второго замера',async()=>{
  await i18n.changeLanguage('en');
  const pm=(date:string,value:number|null)=>({...point(date,value,'pm'),am:null,pm:value===null?null:{pef:value,comparison}});
  const {container}=render(<Chart overview={overview('periods',[
    point('2026-10-01',400,'am'),pm('2026-10-01',410),point('2026-10-02',420,'am'),pm('2026-10-02',null),
    point('2026-10-03',null,'am'),pm('2026-10-03',430),point('2026-10-04',null,'am'),pm('2026-10-04',null)
  ])} appearance="bars" selected={()=>{}} onPosition={()=>{}}/>);
  const marks=[...container.querySelectorAll('[data-sample-bar]')];
  expect(marks).toHaveLength(4);
  expect(marks.map(el=>el.getAttribute('width'))).toEqual(['11','11','11','11']);
  expect(marks[3]).toHaveAttribute('stroke-dasharray','3 2');
  const dates=[...container.querySelectorAll('.chart-date')];
  expect(dates.map(el=>el.textContent)).toEqual(['01','02','03']);
  const startOffset=(mark:Element,date:Element)=>Number(mark.getAttribute('x'))-Number(date.getAttribute('x'));
  expect(startOffset(marks[2]!,dates[1]!)).toBeCloseTo(startOffset(marks[0]!,dates[0]!));
  expect(startOffset(marks[3]!,dates[2]!)).toBeCloseTo(startOffset(marks[1]!,dates[0]!));
});

test('недоступный storage сохраняет рабочие дефолты и не мешает выбору',async()=>{
  const {readAppearance,saveAppearance}=await import('../src/diary/chart-model');
  const get=vi.spyOn(Storage.prototype,'getItem').mockImplementation(()=>{throw new Error('synthetic unavailable');});
  const set=vi.spyOn(Storage.prototype,'setItem').mockImplementation(()=>{throw new Error('synthetic unavailable');});
  try {
    expect(readPreference()).toBe('auto');expect(readAppearance()).toBe('lines');
    expect(()=>savePreference('months')).not.toThrow();expect(()=>saveAppearance('bars')).not.toThrow();
  } finally {get.mockRestore();set.mockRestore();}
});

test.each([['green','green'],['red','red'],['yellow','green']] as const)('дневной столбик %s/%s окрашен целиком равными половинами: AM снизу, PM сверху',async(amZone,pmZone)=>{
  const am={pef:400,comparison:{...comparison,zone:amZone}};
  const pm={pef:500,comparison:{...comparison,zone:pmZone}};
  const data={...point('2026-10-01',450),am,pm,count:2};
  const {container}=render(<Chart overview={overview('days',[data])} appearance="bars" selected={()=>{}} onPosition={()=>{}}/>);
  const bar=container.querySelector('[data-sample-bar=day]')!;
  const parts=[...container.querySelectorAll('[data-day-part]')];
  if(amZone===pmZone) {
    expect(parts).toHaveLength(1);
    expect(parts[0]).toHaveAttribute('height',bar.getAttribute('height'));
    expect(parts[0]).toHaveAttribute('fill',amZone==='green'?'#76a891':'#b65e54');
    return;
  }
  expect(parts).toHaveLength(2);
  const colours={green:'#76a891',red:'#b65e54',yellow:'#e4bd62'};
  expect(parts[0]).toHaveAttribute('data-day-part','am');expect(parts[0]).toHaveAttribute('fill',colours[amZone]);
  expect(parts[1]).toHaveAttribute('data-day-part','pm');expect(parts[1]).toHaveAttribute('fill',colours[pmZone]);
  const height=Number(bar.getAttribute('height')),top=Number(bar.getAttribute('y'));
  expect(Number(parts[0]!.getAttribute('height'))).toBeCloseTo(height/2);
  expect(Number(parts[1]!.getAttribute('height'))).toBeCloseTo(height/2);
  expect(Number(parts[0]!.getAttribute('y'))).toBeCloseTo(top+height/2);
  expect(Number(parts[1]!.getAttribute('y'))).toBeCloseTo(top);
});
test.each(['am','pm'] as const)('одиночный %s: дневной столбик тоньше полной пары, исходная высота и один цвет без пустой части',period=>{
  const sample={pef:500,comparison:{...comparison,zone:'green' as const}};
  const single={...point('2026-10-01',500),am:null,pm:null,[period]:sample};
  const paired={...point('2026-10-02',500),am:sample,pm:sample};
  const {container}=render(<Chart overview={overview('days',[single,paired,point('2026-10-03',null)])} appearance="bars" selected={()=>{}} onPosition={()=>{}}/>);
  const bars=[...container.querySelectorAll('[data-sample-bar=day]')];
  expect(bars).toHaveLength(2);
  expect(Number(bars[0]!.getAttribute('width'))).toBeLessThan(Number(bars[1]!.getAttribute('width')));
  expect(bars[0]!.getAttribute('height')).toBe(bars[1]!.getAttribute('height'));
  const parts=bars[0]!.parentElement!.querySelectorAll('[data-day-part]');
  expect(parts).toHaveLength(1);expect(parts[0]).toHaveAttribute('fill','#76a891');
  expect(parts[0]).toHaveAttribute('height',bars[0]!.getAttribute('height'));
});

test('месячный линейный вид сохраняет численную сводку и разрывы без столбцов',()=>{
  const data=overview('months',[point('2026-08-01',480),point('2026-09-01',null),point('2026-10-01',520)]);
  const {container}=render(<><Chart overview={data} appearance="lines" selected={()=>{}} onPosition={()=>{}}/>
    <MonthlySummary points={data.points} selected={()=>{}}/></>);
  expect(container.querySelector('[data-month-bar]')).toBeNull();
  expect(container.querySelector('[data-series=months]')?.getAttribute('d')?.match(/M/g)).toHaveLength(2);
  expect(container.querySelector('.monthly-summary')).not.toBeNull();
});
test.each(['lines','bars'] as const)('нативный левый край %s равен нулю, ширина исключает пустые крайние дни',async appearance=>{
  const {fireEvent}=await import('@testing-library/react');
  const {shift}=await import('../src/diary/calendar');
  const client=vi.spyOn(HTMLElement.prototype,'clientWidth','get').mockReturnValue(300);
  try {
    const values=Array.from({length:100},(_,i)=>point(shift('2026-01-01',i),i===30||i===60?480:null));
    const {container}=render(<Chart overview={overview('days',values)} appearance={appearance} selected={()=>{}} onPosition={()=>{}}/>);
    const viewport=container.querySelector<HTMLDivElement>('.chart-viewport')!;
    viewport.scrollLeft=0;fireEvent.scroll(viewport);
    expect(viewport.scrollLeft).toBe(0);
    expect(screen.getByRole('button',{name:/Scroll left|Прокрутить влево/})).toBeDisabled();
    expect(viewport.firstElementChild).toHaveStyle({width:'954px'});
    expect(container.querySelector('.chart-visible')).toHaveTextContent(/31/);
  } finally {client.mockRestore();}
});

test.each(['lines','bars'] as const)('%s убирает только крайние пустые дни, сохраняя разрывы и исходные индексы',async appearance=>{
  const {shift}=await import('../src/diary/calendar');
  const values=Array.from({length:8},(_,i)=>point(shift('2026-10-01',i),i===1||i===6?480:null));
  const selected=vi.fn();
  const {container}=render(<Chart overview={overview('days',values)} appearance={appearance} selected={selected} onPosition={()=>{}}/>);
  expect([...container.querySelectorAll('.chart-date')].map(el=>el.textContent)).toEqual(['02','03','04','05','06','07']);
  if(appearance==='lines')expect(container.querySelector('[data-series=days]')?.getAttribute('d')?.match(/M/g)).toHaveLength(2);
  await userEvent.click(container.querySelectorAll('.chart-point[role=button]')[0]!);
  expect(selected).toHaveBeenCalledWith(values[1],1);
});

test('недостаточные месяцы ограничивают график, а численная сводка сохраняет весь период',()=>{
  const values=Array.from({length:8},(_,i)=>({...point(`2026-0${i+1}-01`,null),count:i===2||i===5?1:0}));
  const {container}=render(<><Chart overview={overview('months',values)} selected={()=>{}} onPosition={()=>{}}/>
    <MonthlySummary points={values} selected={()=>{}}/></>);
  expect(container.querySelectorAll('.chart-point')).toHaveLength(4);
  expect(container.querySelectorAll('[data-month-summary]')).toHaveLength(8);
  expect(container.querySelector('.chart-navigation')).toBeNull();
});

test('полностью пустое пятилетие не создаёт прокрутку и календарные узлы графика',()=>{
  const values=Array.from({length:1827},()=>point('2026-10-01',null));
  const {container}=render(<Chart overview={overview('days',values)} selected={()=>{}} onPosition={()=>{}}/>);
  expect(container.querySelector('.chart-navigation')).toBeNull();
  expect(container.querySelector('.chart-point')).toBeNull();
});

test('крайние AM/PM сохраняют целые дни, внутренний пропуск и исходный индекс PM',async()=>{
  const {shift}=await import('../src/diary/calendar');
  const values=Array.from({length:14},(_,i)=>{
    const period=i%2?'pm':'am';
    const value=i===3||i===10?480:null;
    return {...point(shift('2026-10-01',Math.floor(i/2)),value,period),am:period==='am'&&value?{pef:value,comparison}:null,pm:period==='pm'&&value?{pef:value,comparison}:null};
  });
  const selected=vi.fn();
  const {container}=render(<Chart overview={overview('periods',values)} appearance="bars" selected={selected} onPosition={()=>{}}/>);
  expect([...container.querySelectorAll('.chart-date')].map(el=>el.textContent)).toEqual(['02','03','04','05','06']);
  const bars=container.querySelectorAll('[data-sample-bar]');
  expect(bars).toHaveLength(2);
  await userEvent.click(container.querySelectorAll('.chart-point[role=button]')[0]!);
  expect(selected).toHaveBeenCalledWith(values[3],3);
});

test('пробел над графиком включает руку, отпускание и blur отменяют; ввод не перехватывается',async()=>{
  const {fireEvent}=await import('@testing-library/react');
  const {container}=render(<><input aria-label="synthetic input"/><Chart overview={overview('days',[point('2026-10-01',480)])} selected={()=>{}} onPosition={()=>{}}/></>);
  const viewport=container.querySelector('.chart-viewport')!;
  fireEvent.pointerEnter(viewport);
  fireEvent.keyDown(window,{key:' ',code:'Space'});
  expect(viewport).toHaveClass('chart-grab');
  fireEvent.keyUp(window,{key:' ',code:'Space'});expect(viewport).not.toHaveClass('chart-grab');
  const input=screen.getByLabelText('synthetic input');input.focus();
  expect(fireEvent.keyDown(input,{key:' ',code:'Space'})).toBe(true);
  expect(viewport).not.toHaveClass('chart-grab');
  fireEvent.keyDown(window,{key:' ',code:'Space'});fireEvent.blur(window);
  expect(viewport).not.toHaveClass('chart-grab');
});

test.each([0,11])('единственный месяц с данными %s помещается в окно без пустых календарных групп',index=>{
  const client=vi.spyOn(HTMLElement.prototype,'clientWidth','get').mockReturnValue(800);
  try {
    const values=Array.from({length:12},(_,i)=>point(`2026-${String(i+1).padStart(2,'0')}-01`,i===index?480:null));
    const {container}=render(<><Chart overview={overview('months',values)} selected={()=>{}} onPosition={()=>{}}/>
    <MonthlySummary points={values} selected={()=>{}}/></>);
    const viewport=container.querySelector<HTMLDivElement>('.chart-viewport')!;
    const cx=Number(container.querySelector('.chart-point circle')!.getAttribute('cx'));
    expect(cx-viewport.scrollLeft).toBeCloseTo(400,0);
    expect(container.querySelectorAll('.chart-point')).toHaveLength(1);
    expect(viewport.firstElementChild).toHaveStyle({width:'800px'});
    expect(container.querySelector('.chart-navigation')).toBeNull();
  } finally {client.mockRestore();}
});
