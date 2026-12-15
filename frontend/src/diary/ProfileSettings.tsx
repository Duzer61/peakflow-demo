import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ApiError, UnknownOperation, type authApi } from '../api/auth';
import { ComparisonForm, type ComparisonState, type Settings, type Preview } from './ComparisonForm';
import { ComparisonSummary } from "./ComparisonSummary";
import { Modal } from './Modal';
import './diary.css';

export type ProfileSettingsProps = {
  api: ReturnType<typeof authApi>; identity: string; active: boolean; disabled: boolean;
  resolved: number; pending: boolean; checking: boolean; checkResult: () => Promise<void>;
  execute: (action: () => Promise<unknown>, success?: () => void) => Promise<boolean | undefined>;
  expire: () => void; changed: () => void;
};

export function ProfileSettings({api,identity,active,disabled,resolved,pending,checking,checkResult,execute,expire,changed}: ProfileSettingsProps) {
  const {t}=useTranslation();
  const [open,setOpen]=useState(false);
  const [current,setCurrent]=useState<ComparisonState|null>(null);
  const [error,setError]=useState('');
  const [saved,setSaved]=useState(false);
  const trigger=useRef<HTMLButtonElement>(null);
  const returningFocus=useRef(false);
  useEffect(()=>{if(returningFocus.current&&!open&&!disabled){returningFocus.current=false;trigger.current?.focus();}},[open,disabled]);
  const finishPending=useRef<(() => void)|null>(null);
  const timezone=Intl.DateTimeFormat().resolvedOptions().timeZone;
  const parameters=useQuery({queryKey:['diary-settings',identity,timezone],queryFn:()=>api.comparison(timezone),enabled:active,retry:false,staleTime:Infinity,refetchOnWindowFocus:false,refetchOnReconnect:false});
  useEffect(()=>{if(parameters.error instanceof ApiError&&parameters.error.code==='authentication_required')expire();},[parameters.error,expire]);
  useEffect(()=>{if(resolved){const finish=finishPending.current;finishPending.current=null;finish?.();}},[resolved]);
  const close=()=>{returningFocus.current=true;setOpen(false);setCurrent(null);};
  const failure=async(error:unknown)=>{
    if(error instanceof ApiError&&error.code==='comparison_revision_conflict'){
      try {setCurrent(await api.comparison(timezone));}
      catch (readError) {if(readError instanceof ApiError&&readError.code==='authentication_required')expire();}
    }
    if(error instanceof ApiError&&error.code==='authentication_required')expire();
    setError(error instanceof UnknownOperation?'unknown':error instanceof ApiError?`errors.${error.code}`:'errors.storage_unavailable');
  };
  const finish=()=>{close();setSaved(true);setError('');changed();void parameters.refetch();};
  const preview=async(revision:number,settings:Settings)=>{
    setError('');
    try{return await api.previewComparison(revision,settings,timezone);}
    catch(error){await failure(error);throw error;}
  };
  const apply=(review:Preview,settings:Settings)=>{
    finishPending.current=finish;setError('');
    return execute(async()=>{
      try{return await api.applyComparison(review,settings,timezone);}
      catch(error){if(!(error instanceof UnknownOperation))finishPending.current=null;await failure(error);throw error;}
    },()=>{finishPending.current=null;finish();});
  };
  return <section className="profile-pef" aria-label={t('d.pefSettings')}>
    <h3>{t('d.pefSettings')}</h3><p>{t('d.settingsHelp')}</p>
    {parameters.data?<ComparisonSummary value={parameters.data.comparison}/>:parameters.isPending
      ?<p role="status">{t('loading')}</p>:<><p role="alert">{t('errors.storage_unavailable')}</p><button disabled={disabled} onClick={()=>void parameters.refetch()}>{t('retry')}</button></>}
    <button ref={trigger} disabled={disabled||!parameters.data} onClick={()=>{setOpen(true);setCurrent(null);setError('');setSaved(false);void parameters.refetch();}}>{t('d.setupPef')}</button>
    {saved&&<p role="status" className="notice">{t('d.settingsSaved')}</p>}
    {open&&parameters.data&&<Modal title={t('d.setupPef')} suspended={!active} disabled={disabled} close={close}>
      <ComparisonForm initial={parameters.data} current={current} disabled={disabled} preview={preview} apply={apply} close={close}/>
      {error&&<p className="error" role="alert">{t(error,{defaultValue:t('errors.internal_error')})}</p>}
      {pending&&<button disabled={checking} onClick={()=>void checkResult()}>{t('checkResult')}</button>}
    </Modal>}
  </section>;
}
