import { useEffect, useRef, useState } from 'react';
import type { RefObject } from 'react';

// Состояние жеста живёт только до отпускания клавиши/ухода из окна.
export function useSpacePan(viewport: RefObject<HTMLDivElement | null>, move: (left:number)=>void) {
  const [held,setHeld]=useState(false),[dragging,setDragging]=useState(false);
  const gesture=useRef({hover:false,held:false,startX:0,left:0,pointer:null as number|null,suppressClick:false});
  const moveRef=useRef(move);moveRef.current=move;
  useEffect(()=>{
    const finish=()=>{
      const state=gesture.current;
      if(state.pointer!==null&&viewport.current?.hasPointerCapture(state.pointer))viewport.current.releasePointerCapture(state.pointer);
      state.pointer=null;state.held=false;setHeld(false);setDragging(false);
    };
    const down=(event:KeyboardEvent)=>{
      if(event.code!=='Space'||(!gesture.current.hover&&!gesture.current.held))return;
      const target=event.target;
      if(target instanceof Element&&target.closest('input,textarea,select,[contenteditable]:not([contenteditable="false"])'))return;
      event.preventDefault();event.stopPropagation();
      gesture.current.held=true;setHeld(true);
    };
    const up=(event:KeyboardEvent)=>{if(event.code==='Space'&&gesture.current.held){event.preventDefault();event.stopPropagation();finish();}};
    window.addEventListener('keydown',down,true);window.addEventListener('keyup',up,true);window.addEventListener('blur',finish);
    return()=>{window.removeEventListener('keydown',down,true);window.removeEventListener('keyup',up,true);window.removeEventListener('blur',finish);};
  },[viewport]);
  return {
    className:dragging?' chart-dragging':held?' chart-grab':'',
    onPointerEnter:()=>{gesture.current.hover=true;},
    onPointerLeave:()=>{gesture.current.hover=false;},
    onPointerDown:(event:React.PointerEvent<HTMLDivElement>)=>{
      const state=gesture.current;
      state.suppressClick=false;
      if(!state.held||event.button!==0||event.pointerType==='touch')return;
      event.preventDefault();event.stopPropagation();
      state.pointer=event.pointerId;state.startX=event.clientX;state.left=event.currentTarget.scrollLeft;state.suppressClick=true;
      event.currentTarget.setPointerCapture(event.pointerId);setDragging(true);
    },
    onPointerMove:(event:React.PointerEvent<HTMLDivElement>)=>{
      const state=gesture.current;
      if(state.pointer!==event.pointerId)return;
      event.preventDefault();moveRef.current(state.left+state.startX-event.clientX);
    },
    onPointerUp:(event:React.PointerEvent<HTMLDivElement>)=>{
      const state=gesture.current;
      if(state.pointer!==event.pointerId)return;
      if(event.currentTarget.hasPointerCapture(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
      state.pointer=null;setDragging(false);
    },
    onLostPointerCapture:()=>{gesture.current.pointer=null;setDragging(false);},
    onPointerCancel:()=>{gesture.current.pointer=null;gesture.current.held=false;setHeld(false);setDragging(false);},
    onClickCapture:(event:React.MouseEvent<HTMLDivElement>)=>{
      if(gesture.current.held||gesture.current.suppressClick){event.preventDefault();event.stopPropagation();}
    },
  };
}
