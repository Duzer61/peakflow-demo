import { useEffect, useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

export function RefreshHelp() {
  const {t}=useTranslation();
  const id=useId();
  const [open,setOpen]=useState(false);
  const element=useRef<HTMLSpanElement>(null);
  useEffect(()=>{
    if(!open)return;
    const close=(event:PointerEvent)=>{if(event.target instanceof Node&&!element.current?.contains(event.target))setOpen(false);};
    document.addEventListener('pointerdown',close);
    return()=>document.removeEventListener('pointerdown',close);
  },[open]);
  return <span ref={element} className="refresh-hint" onMouseEnter={()=>setOpen(true)} onMouseLeave={()=>setOpen(false)} onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget))setOpen(false);}}>
    <button type="button" className="help-icon" aria-label={t('d.refreshWhy')} aria-describedby={open?id:undefined} aria-expanded={open} onFocus={()=>setOpen(true)} onClick={()=>setOpen(true)} onKeyDown={event=>{if(event.key==='Escape'){event.stopPropagation();setOpen(false);}}}>ⓘ</button>
    {open&&<span id={id} role="tooltip">{t('d.refreshHelp')}</span>}
  </span>;
}
