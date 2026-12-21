import { type ReactNode, useId, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { scaleLinear } from 'd3-scale';
import { line } from 'd3-shape';
import { useTranslation } from 'react-i18next';
import { useSpacePan } from './useSpacePan';
import { chartWindow, chartGroups, formatDay, type Appearance, type Point, type S } from './chart-model';
import { DATE_RANGE_SEPARATOR, UNAVAILABLE_DISPLAY } from './display';
import './chart.css';
type PeriodLineStyle = 'alternating' | 'separate';
// Для возврата к двум линиям дневника достаточно выбрать 'separate'.
const DEFAULT_PERIOD_LINE_STYLE: PeriodLineStyle = 'alternating';
const MIN_PERIOD_SLOT_WIDTH = 18;
const TOUCH_PERIOD_SLOT_WIDTH = 26;
const MAX_PERIOD_HIT_WIDTH = 44;
// Ширина полной подписи при стандартном шрифте 10 px с запасом между слотами.
const FULL_PERIOD_LABEL_WIDTH = {ru:23,en:31};
const MIN_PERIOD_LABEL_SCALE = 0.8;
const COMPACT_PERIOD_LABEL_WIDTH = 52;
const DENSE_PLOT_MIN_WIDTH = 540;
const PERIOD_BAR_WIDTH = 11;
const PLOT_SIDE_PADDING = 12;
const PLOT_HORIZONTAL_PADDING = 2 * PLOT_SIDE_PADDING;
const PLOT_TOP = 30;
const COMPACT_PLOT_HEIGHT = 216;
const DESKTOP_LINE_HEIGHT = 288;
const WIDE_PLOT_MIN_WIDTH = 600;
const AXIS_LABEL_SPACE = 88;
const PERIOD_LINE_MARK_RADIUS = 4;
const DAILY_LINE_MARK_RADIUS = PERIOD_LINE_MARK_RADIUS + 0.5;
const MONTHLY_LINE_MARK_RADIUS = 4.5;
export type ChartProps = { overview: S['Overview']; appearance?: Appearance; periodLineStyle?: PeriodLineStyle; selected: (point: Point, index: number) => void; initialScroll?: number | undefined; restoreFocus?: number | undefined; restoreSummary?: boolean | undefined; focusHeading?: boolean; onPosition: (left: number) => void; appearanceControl?: ReactNode };
const colours = {red:'#b65e54',yellow:'#e4bd62',green:'#76a891',none:'#d7dedb'};

function DailyLineMark({x,y,point,uniform,fill}: {
  x:number; y:number; point:Point; uniform:boolean; fill:(sample:Point['am'])=>string;
}) {
  const radius=DAILY_LINE_MARK_RADIUS;
  const stroke='#526b63';
  const dashHalfWidth=radius/4;
  return <g transform={`translate(${x} ${y})`} aria-hidden="true">
    {!uniform&&(['am','pm'] as const).map((period,index)=>{
      // Направление дуги задаёт левую половину для утра и правую для вечера.
      const centre=(index===0?-1:1)*radius/2;
      return <g key={period}>
        <path data-day-part={period} d={`M0 ${-radius}A${radius} ${radius} 0 0 ${index} 0 ${radius}Z`} fill={fill(point[period])}/>
        {!point[period]&&<line data-missing="true" x1={centre-dashHalfWidth} x2={centre+dashHalfWidth} y1="0" y2="0" stroke={stroke}/>}
      </g>;
    })}
    <circle r={radius} fill={uniform?fill(point.am):'none'} className="chart-marker"/>
  </g>;
}

export function Chart({overview,appearance="lines",periodLineStyle=DEFAULT_PERIOD_LINE_STYLE,selected,initialScroll,restoreFocus,restoreSummary,focusHeading,onPosition,appearanceControl}: ChartProps) {
  const {t,i18n}=useTranslation();
  const id=useId().replace(/:/g,'');
  const heading=useRef<HTMLHeadingElement>(null);
  const scroll=useRef<HTMLDivElement>(null);
  const nodes=useRef(new Map<number,SVGGElement>());
  const [viewport,setViewport]=useState({left:0,width:800});
  const {points,detail}=overview;
  const monthly=detail==='months', periods=detail==='periods', bars=appearance==='bars';
  const alternating=periods&&!bars&&periodLineStyle==='alternating';
  const hasZoneBackground=overview.zone_bands.some(band=>band.red_upper!==null&&band.green_lower!==null);
  const groups=chartGroups(points,detail);
  const groupCount=groups.end-groups.start;
  const groupSize=periods?2:1;
  // Ширина слота ограничивает плотность точек и ширину области нажатия.
  const minPeriodSlot = viewport.width >= DENSE_PLOT_MIN_WIDTH
    ? MIN_PERIOD_SLOT_WIDTH : TOUCH_PERIOD_SLOT_WIDTH;
  const minStep=alternating?groupSize*minPeriodSlot:monthly||periods?38:30;
  const step=Math.max(minStep, (viewport.width-PLOT_HORIZONTAL_PADDING)/Math.max(1,groupCount));
  const periodSlot = step / groupSize;
  const fullPeriodLabelWidth = FULL_PERIOD_LABEL_WIDTH[i18n.resolvedLanguage==='en'?'en':'ru'];
  const periodLabelScale = Math.min(1,periodSlot/fullPeriodLabelWidth);
  const fullPeriodLabels = periodLabelScale >= MIN_PERIOD_LABEL_SCALE;
  const narrowPeriodLabels = !fullPeriodLabels && step < COMPACT_PERIOD_LABEL_WIDTH;
  const groupOf=(index:number)=>Math.floor(index/groupSize);
  // Отсекаем только пустые крайние группы. Индексы исходного снимка остаются
  // прежними для подробностей, клавиатуры и возврата из месячной сводки.
  const groupX=(index:number)=>(index-groups.start)*step+step/2+PLOT_SIDE_PADDING;
  const paired=(index:number)=>periods&&points[index-index%2]?.pef!==null&&points[index-index%2+1]?.pef!==null;
  const [focused,setFocused]=useState(restoreFocus ?? Math.max(0,points.findLastIndex(p=>monthly?p.count>0:p.pef!==null)));
  const [moveFocus,setMoveFocus]=useState(restoreFocus!==undefined);
  const width=Math.max(viewport.width,groupCount*step+PLOT_HORIZONTAL_PADDING);
  const bounds={min:0,max:Math.max(0,width-viewport.width)};
  const previousBounds=useRef<{min:number;max:number}|null>(null);
  const clamp=(left:number)=>Math.max(bounds.min,Math.min(bounds.max,left));
  const setPosition=(left:number)=>{
    const el=scroll.current;if(!el)return;
    el.scrollLeft=clamp(left);setViewport({left:el.scrollLeft,width:el.clientWidth||800});onPosition(el.scrollLeft);
  };
  const pan=useSpacePan(scroll,setPosition);
  // Шкала всего диапазона не меняется при прокрутке. Это только геометрия, не пересчёт данных.
  const values=[...points.flatMap(p=>p.pef===null?[]:[p.pef]),...(!bars?overview.zone_bands.flatMap(b=>b.green_lower===null?[]:[b.green_lower]):[])];
  const top=Math.max(100,Math.ceil(Math.max(0,...values)*1.12/100)*100);
  const plotHeight = !bars && viewport.width >= WIDE_PLOT_MIN_WIDTH
    ? DESKTOP_LINE_HEIGHT : COMPACT_PLOT_HEIGHT;
  const plotBottom = PLOT_TOP + plotHeight;
  const dateLabelY = plotBottom + 31;
  const chartHeight = plotBottom + AXIS_LABEL_SPACE;
  const y=scaleLinear().domain([0,top]).range([plotBottom,PLOT_TOP]);
  // В одной линии центры полусуточных слотов равноудалены, включая пропуски.
  const periodOffset=alternating?step/4:6.5;
  const x=(index:number)=>groupX(groupOf(index))+(periods?(index%2===0?-periodOffset:periodOffset):0);
  // При смене вида позиция прокрутки ещё относится к прежней ширине диаграммы.
  // Окно и подпись должны учитывать новые границы уже при первой отрисовке.
  const visibleLeft=clamp(viewport.left);
  const windowed=chartWindow(visibleLeft,viewport.width,step,groupCount);
  const firstIndex=(groups.start+windowed.start)*groupSize;
  const visible=points.slice(firstIndex,(groups.start+windowed.end)*groupSize).map((p,i)=>({p,index:i+firstIndex}));
  const indices=Array.from(new Set([...visible.map(v=>v.index),focused])).filter(i=>points[i]&&groupOf(i)>=groups.start&&groupOf(i)<groups.end);
  const firstVisibleGroup=Math.min(groups.end-1,groups.start+Math.floor(visibleLeft/step));
  const lastVisibleGroup=Math.min(groups.end-1,groups.start+Math.floor((visibleLeft+viewport.width-PLOT_HORIZONTAL_PADDING)/step));
  const from=firstVisibleGroup*groupSize;
  const to=Math.min(points.length-1,(Math.max(firstVisibleGroup,lastVisibleGroup)+1)*groupSize-1);
  const label=(p:Point)=>`${formatDay(p.start,i18n.language)}${monthly?`${DATE_RANGE_SEPARATOR}${formatDay(p.end,i18n.language)}`:p.period?` · ${t(`d.${p.period}`)}`:''} · ${p.mean?.display ?? p.pef ?? t(p.count?'chart.insufficient':'chart.empty')}${p.pef!==null?` ${t('d.unit')}`:''}`;
  const periodShort=(period:'am'|'pm')=>t(narrowPeriodLabels
    ? (period==='am'?'chart.amNarrow':'chart.pmNarrow')
    : (period==='am'?'chart.amShort':'chart.pmShort'));
  const periodLabelFits=(px:number,labelWidth:number)=>{
    const margin=labelWidth/2;
    return px-margin>=visibleLeft&&px+margin<=visibleLeft+viewport.width;
  };
  useLayoutEffect(()=>{
    const element=scroll.current;
    if(!element)return;

    const measure=()=>{
      if(!element.clientWidth)return;
      setViewport({left:element.scrollLeft,width:element.clientWidth||800});
    };
    measure();
    if(focusHeading){heading.current?.focus();heading.current?.scrollIntoView({block:"start"});}
    const observer=typeof ResizeObserver==='undefined'?null:new ResizeObserver(measure);
    observer?.observe(element);
    return ()=>observer?.disconnect();
  },[initialScroll]);
  useLayoutEffect(()=>{
    const el=scroll.current;if(!el)return;
    const previous=previousBounds.current;
    const atEnd=previous!==null&&el.scrollLeft>=previous.max-1;
    const target=previous===null?(initialScroll??bounds.max):atEnd?bounds.max:el.scrollLeft;
    previousBounds.current=bounds;
    setPosition(target);
  },[bounds.min,bounds.max,initialScroll]);
  useEffect(()=>{if(restoreFocus!==undefined){setFocused(restoreFocus);setMoveFocus(true);}},[restoreFocus]);
  useLayoutEffect(()=>{
    if(moveFocus){(restoreSummary ? scroll.current?.closest(".period-section")?.querySelector<HTMLButtonElement>(`[data-month-summary="${focused}"]`) : nodes.current.get(focused))?.focus({preventScroll:true});setMoveFocus(false);}
  },[focused,moveFocus,viewport,restoreSummary]);
  const focusAt=(index:number, move=true)=>{
    const el=scroll.current;
    if(!el)return;
    el.scrollLeft=clamp(x(index)-el.clientWidth/2);
    setViewport({left:el.scrollLeft,width:el.clientWidth||800});
    onPosition(el.scrollLeft);
    if(move){setFocused(index);setMoveFocus(true);}
  };
  const scrollBy=(direction:-1|1)=>{
    const el=scroll.current;
    if(!el)return;
    // Одна формула для обоих направлений; перекрытие — целая календарная группа.
    const distance=Math.max(1,Math.floor(el.clientWidth/step)-1)*step;
    el.scrollLeft=clamp(el.scrollLeft+direction*distance);
    setViewport({left:el.scrollLeft,width:el.clientWidth||800});
    onPosition(el.scrollLeft);
  };
  const seriesKeys=periods?(alternating?(['periods'] as const):(['am','pm'] as const)):monthly?(['months'] as const):(['days'] as const);
  const series=(key:(typeof seriesKeys)[number])=>{
    let data=visible;
    if(key==='am'||key==='pm') data=visible.filter(v=>v.p.period===key);
    if(key==='periods'){
      // Только для линии пропускаем пустую половину дня. Полностью пустой день
      // остаётся в данных, чтобы defined разорвал путь между соседними днями.
      data=visible.filter(({p,index})=>{
        if(p.pef!==null)return true;
        const otherIndex=p.period==='am'?index+1:index-1;
        return points[otherIndex]?.pef===null;
      });
    }
    return line<(typeof visible)[number]>().defined(v=>v.p.pef!==null).x(v=>x(v.index)).y(v=>y(v.p.pef!))(data)??'';
  };
  const fill=(sample:S['SampleValue']|null)=>!sample?'white':sample.comparison.zone?colours[sample.comparison.zone]:`url(#${id}-none)`;
  return <section className="chart-section" aria-label={t('chart.title')}>
    <h3 tabIndex={-1} ref={heading}>{t('chart.title')} <span className="chart-kind">{t(`chart.${detail}`)}</span></h3>
    <p className="muted">{t(alternating?'chart.alternatingHelp':monthly?(bars?'chart.monthHelp':'chart.monthLineHelp'):bars&&periods?'chart.barHelp':periods?'chart.periodHelp':bars?'chart.dayBarHelp':'chart.dayHelp')}</p>
    <p className="chart-visible" aria-live="polite">{t('chart.visible')}: {groupCount?`${formatDay(points[from]!.start,i18n.language,true)}${DATE_RANGE_SEPARATOR}${formatDay(points[to]!.end,i18n.language,true)}`:t('chart.empty')}</p>
    <div className={`chart-layout${periods?' chart-periods':''}${bounds.max>bounds.min+1?' chart-overflow':''}`}>
      {bounds.max>bounds.min+1&&<div className="chart-navigation">
        <button type="button" disabled={visibleLeft<=bounds.min+1} aria-label={t('chart.scrollLeft')} onClick={()=>scrollBy(-1)}>←</button>
        <button type="button" disabled={visibleLeft>=bounds.max-1} aria-label={t('chart.scrollRight')} onClick={()=>scrollBy(1)}>→</button>
      </div>}
    <div className="chart-frame">
      <svg className="chart-axis" width="46" height={chartHeight} aria-hidden="true"><text x="0" y="14">{t('d.unit')}</text>{y.ticks(4).map(v=><text key={v} x="32" y={y(v)+4} textAnchor="end">{v}</text>)}</svg>
      <div {...pan} className={`chart-viewport${pan.className}`} style={{overflowX:bounds.max>bounds.min+1?'auto':'hidden'}} ref={scroll} onScroll={event=>{
        // Нативную прокрутку только читаем: обратная запись во время перетаскивания
        // ползунка боролась с браузером и вызывала отскоки у искусственных границ.
        const el=event.currentTarget;setViewport({left:el.scrollLeft,width:el.clientWidth||800});onPosition(el.scrollLeft);
      }}>

        <div style={{width,height:chartHeight,position:'relative'}}>
        <svg className="chart-plot" role="group" width={(windowed.end-windowed.start)*step+PLOT_HORIZONTAL_PADDING} height={chartHeight} style={{position:'absolute',left:windowed.start*step}} viewBox={`${windowed.start*step} 0 ${(windowed.end-windowed.start)*step+PLOT_HORIZONTAL_PADDING} ${chartHeight}`} aria-label={t('chart.title')}
          onKeyDown={event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();
            const available=points.flatMap((p,i)=>(monthly?p.count>0:p.pef!==null)?[i]:[]);
            const pos=available.indexOf(focused);const next=event.key==='Home'?available[0]:event.key==='End'?available.at(-1):available[Math.max(0,Math.min(available.length-1,pos+(event.key==='ArrowRight'?1:-1)))];
            if(next!==undefined)focusAt(next);
          }}>
          <defs>{(['none','red','yellow','green'] as const).map((zone,i)=><pattern key={zone} id={`${id}-${zone}`} width={zone==='none'?6:8} height={zone==='none'?6:8} patternUnits="userSpaceOnUse"><rect width="8" height="8" fill={colours[zone]}/>{zone==='green'?<circle cx="2" cy="2" r=".8" fill="#315c48"/>:<path d={i===2?'M0 4H8':'M-2 2L2 -2M0 6L6 0M4 8L8 4'} stroke={zone==='none'?'#71827a':'#684e3b'} strokeWidth=".7" opacity=".6"/>}</pattern>)}
          <linearGradient id={`${id}-shine`}><stop stopColor="white" stopOpacity=".20"/><stop offset=".45" stopColor="white" stopOpacity=".025"/><stop offset="1" stopColor="black" stopOpacity=".09"/></linearGradient>
          <filter id={`${id}-shadow`} x="-50%" y="-5%" width="200%" height="112%"><feDropShadow dx=".7" dy=".8" stdDeviation=".6" floodColor="#37403f" floodOpacity=".10"/></filter></defs>
          {!bars&&overview.zone_bands.map(band=>{
            const dayIndex=(day:string)=>(Date.parse(day)-Date.parse(overview.context.range.start))/86400000;
            const left=monthly?PLOT_SIDE_PADDING:PLOT_SIDE_PADDING+(dayIndex(band.start)-groups.start)*step;
            const right=monthly?PLOT_SIDE_PADDING+groupCount*step:PLOT_SIDE_PADDING+(dayIndex(band.end)+1-groups.start)*step;
            const begin=Math.max(left,PLOT_SIDE_PADDING,windowed.start*step);
            const end=Math.min(right,PLOT_SIDE_PADDING+groupCount*step,windowed.end*step+PLOT_HORIZONTAL_PADDING);
            if(end<=begin)return null;
            const red=y(Math.min(top,band.red_upper??0)), green=y(Math.min(top,band.green_lower??0));
            return <g key={band.start} data-zone-band={band.start} aria-hidden="true">
              {band.red_upper===null||band.green_lower===null?<rect x={begin} y={PLOT_TOP} width={end-begin} height={plotHeight} fill="#f0f3f2"><title>{t(`d.${band.unavailable??"noComparison"}`)}</title></rect>:<>
                <rect data-zone="red" x={begin} y={red} width={end-begin} height={plotBottom-red} fill="#fbe1eb"/>
                <rect data-zone="yellow" x={begin} y={green} width={end-begin} height={red-green} fill="#fff4d7"/>
                <rect data-zone="green" x={begin} y={PLOT_TOP} width={end-begin} height={green-PLOT_TOP} fill="#d9f7eb"/>
                {[red,green].map((height,i)=><line key={i} x1={begin} x2={end} y1={height} y2={height} stroke="#82968b" strokeWidth=".7"/>)}
              </>}
            </g>;
          })}
          {y.ticks(4).map(v=><line key={v} x1={windowed.start*step} x2={width} y1={y(v)} y2={y(v)} className="chart-grid"/>)}
          {!bars&&visible.map(({p,index})=>{
            if(!alternating&&p.period==='pm')return null;
            const guideX=alternating?x(index):groupX(groupOf(index));
            return <line key={index} className="chart-grid-vertical" x1={guideX} x2={guideX}
              y1={PLOT_TOP} y2={plotBottom} aria-hidden="true"/>;
          })}
          {!bars&&seriesKeys.map(s=><path key={s} data-series={s} d={series(s)} fill="none" className="chart-series" strokeDasharray={s==='pm'?'5 4':undefined}/>)}
          {indices.map(index=>{const p=points[index]!;const px=x(index),py=y(p.pef??0);const dayParts=(['am','pm'] as const).filter(part=>p[part]!==null);const uniformDay=p.am!==null&&p.pm!==null&&p.am.comparison.zone===p.pm.comparison.zone;const daySegments=uniformDay?(['am'] as const):dayParts;const barWidth=periods?PERIOD_BAR_WIDTH:!monthly&&dayParts.length===1?14:18;const show=monthly||p.pef!==null;
            // У одиночного столбца область нажатия шире и остаётся внутри своего дня.
            const hitWidth=alternating?Math.min(periodSlot,MAX_PERIOD_HIT_WIDTH):paired(index)?13:bars&&periods?24:28;
            let bottom=plotBottom;
            let stripLeft=px-14;
            return <g key={index} ref={node=>{if(node)nodes.current.set(index,node);else nodes.current.delete(index);}} role={show?'button':undefined} tabIndex={show?(focused===index?0:-1):undefined}
              aria-label={show?label(p):undefined} onFocus={()=>setFocused(index)} onClick={()=>show&&selected(p,index)} onKeyDown={event=>{if(show&&['Enter',' '].includes(event.key)){event.preventDefault();selected(p,index);}}} className="chart-point">
              {show&&<rect x={px-hitWidth/2} y="20" width={hitWidth} height={plotHeight+24} fill="transparent" className="chart-hit"/>}
              {monthly&&bars?p.pef===null?<text x={px} y="234" textAnchor="middle" className="chart-empty">{p.count?(i18n.language==='en'?'N/A':'НД'):UNAVAILABLE_DISPLAY}</text>:<>
                <g filter={`url(#${id}-shadow)`}><rect data-month-bar="true" x={px-9} y={py} width="18" height={plotBottom-py} rx="4" fill="#d7dedb"/>
                <clipPath id={`${id}-bar-${index}`}><rect x={px-9} y={py} width="18" height={plotBottom-py} rx="4"/></clipPath>
                <g clipPath={`url(#${id}-bar-${index})`}>{(p.shares??[]).map(share=>{const h=(plotBottom-py)*share.fraction;bottom-=h;return <rect key={share.zone??'none'} x={px-9} y={bottom} width="18" height={h} fill={`url(#${id}-${share.zone??'none'})`}/>;})}</g>
                <rect x={px-9} y={py} width="18" height={plotBottom-py} rx="4" fill={`url(#${id}-shine)`} className="bar-sheen"/></g>
                <text x={px} y={py-8} textAnchor="middle" className="chart-number">{p.mean?.display}</text>
              </>:p.pef!==null?bars?<g filter={`url(#${id}-shadow)`}>
                <clipPath id={`${id}-sample-${index}`}><rect x={px-barWidth/2} y={py} width={barWidth} height={plotBottom-py} rx="3"/></clipPath>
                <g clipPath={`url(#${id}-sample-${index})`}>
                  {periods?<rect x={px-barWidth/2} y={py} width={barWidth} height={plotBottom-py} fill={fill(p.period==='pm'?p.pm:p.am)}/>:daySegments.map((part,i)=>{
                    // Цвета уже рассчитаны сервером; половины обозначают периоды,
                    // а не вклад величины замера в среднее. У одиночного — весь столбец.
                    const height=(plotBottom-py)/daySegments.length;
                    return <rect key={part} data-day-part={uniformDay?'am pm':part} x={px-barWidth/2} y={plotBottom-(i+1)*height} width={barWidth} height={height} fill={fill(p[part])}/>;
                  })}
                  <rect x={px-barWidth/2} y={py} width={barWidth} height={plotBottom-py} fill={`url(#${id}-shine)`}/>
                </g>
                <rect data-sample-bar={p.period??'day'} x={px-barWidth/2} y={py} width={barWidth} height={plotBottom-py} rx="3" fill="none" stroke="#4b635b" strokeWidth=".7" strokeDasharray={p.period==='pm'?'3 2':undefined}/>
              </g>:monthly?<circle cx={px} cy={py} r={MONTHLY_LINE_MARK_RADIUS} fill="#8ca69d" className="chart-marker"/>:
                periods?p.period==='pm'&&!alternating?<rect x={px-5} y={py-5} width="10" height="10" fill={fill(p.pm)} className="chart-marker"/>:
                <circle cx={px} cy={py} r={alternating?PERIOD_LINE_MARK_RADIUS:5} fill={fill(p.period==='pm'?p.pm:p.am)} className="chart-marker"/>:
                <DailyLineMark x={px} y={py} point={p} uniform={uniformDay} fill={fill}/>:null}
              {alternating&&p.period ? <>
                {fullPeriodLabels&&periodLabelFits(px,fullPeriodLabelWidth*periodLabelScale)&&
                  <text x={px} y={dateLabelY} textAnchor="middle" className="chart-date" aria-hidden="true">
                    <tspan fontSize={`${periodLabelScale}em`}>
                      {t('chart.periodDate',{day:p.start.slice(-2),period:periodShort(p.period)})}
                    </tspan>
                </text>}
                {!fullPeriodLabels&&p.period==='am'&&periodLabelFits(groupX(groupOf(index)),step)&&
                  <text x={groupX(groupOf(index))} y={dateLabelY} textAnchor="middle" className="chart-date" aria-hidden="true">
                    {t('chart.compactPeriodDate',{day:p.start.slice(-2),am:periodShort('am'),pm:periodShort('pm')})}
                  </text>}
              </>:(!periods||p.period==='am')&&<text x={groupX(groupOf(index))} y={dateLabelY} textAnchor="middle" className="chart-date">{monthly?new Intl.DateTimeFormat(i18n.language,{month:'short',timeZone:'UTC'}).format(new Date(`${p.start}T12:00:00Z`)):p.start.slice(-2)}</text>}
              {monthly&&!bars&&!!p.shares?.length&&<g data-month-zone-strip aria-hidden="true">
                {p.shares.map(share=>{
                  const width=28*share.fraction;
                  const left=stripLeft;
                  stripLeft+=width;
                  return <rect key={share.zone??'none'} x={left} y={plotBottom+74} width={width} height="8" fill={`url(#${id}-${share.zone??'none'})`}/>;
                })}
              </g>}
              {monthly&&<><text x={px} y={plotBottom+48} textAnchor="middle" className="chart-date">{p.start.slice(0,4)}</text><text x={px} y={plotBottom+68} textAnchor="middle" className="chart-number">{p.coverage?.display}</text></>}
            </g>;
          })}
        </svg></div>
      </div>
    </div>
    </div>
    {appearanceControl}
    {!bars&&!hasZoneBackground&&<p className="muted">{t('chart.noZoneBackground')}</p>}
    {monthly&&!bars&&<p className="muted zone-background-help">{t('chart.monthZoneLegend')}</p>}
    <ul className="chart-legend">{periods&&(['am','pm'] as const).map(period=><li key={period}>
      {alternating?<strong>{periodShort(period)}</strong>:period==='am'?(bars?'▮':'● ━'):(bars?'▯ ┄':'■ ┄')} {t(`d.${period}`)}
    </li>)}{(['green','yellow','red','none'] as const).map(zone=><li key={zone}><span className={`legend-swatch swatch-${zone}`} aria-hidden="true"/>{t(zone==='none'?'d.noComparison':`d.${zone}`)}</li>)}</ul>
    <p className="muted chart-zone-help">{t('d.zoneHelp')}</p>
  </section>;
}

export function MonthlySummary({points,selected}: {points:Point[]; selected:ChartProps["selected"]}) {
  const {t,i18n}=useTranslation();
  return <section className="monthly-summary" aria-label={t('chart.monthly')}><h4>{t('chart.monthly')}</h4>{points.map((p,index)=><article key={p.start}>
      <button type="button" data-month-summary={index} onClick={()=>selected(p,index)}>{t('chart.month')}: {formatDay(p.start,i18n.language)}{DATE_RANGE_SEPARATOR}{formatDay(p.end,i18n.language)}</button>
      <p>{t('d.mean')}: {p.mean?.display??UNAVAILABLE_DISPLAY} {p.pef!==null?t('d.unit'):''} · {t('d.coverage')}: {p.coverage?.display??UNAVAILABLE_DISPLAY} ({t('chart.expected',{count:p.coverage?.count??p.count,expected:p.coverage?.expected??0})})</p>
      {p.pef===null&&<p className="muted">{t(p.count?'chart.insufficient':'chart.empty')}</p>}
      {!!p.shares?.length&&<ul>{p.shares.map(share=><li key={share.zone??'none'}>{t(share.zone?`d.${share.zone}`:'d.noComparison')}: {share.display} ({share.count})</li>)}</ul>}
    </article>)}</section>;
}
