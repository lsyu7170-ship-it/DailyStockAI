import {lazy, Suspense} from 'react';
import {Link, useSearchParams} from 'react-router-dom';
import {useUiLanguage} from '../contexts/UiLanguageContext';
import {PageLoadingFallback} from '../components/layout/RouteBoundary';

const StockScreeningPage = lazy(()=>import('./StockScreeningPage'));
const StrengthRadarPage = lazy(()=>import('./StrengthRadarPage'));
const ScreeningWorkbenchPage = lazy(()=>import('./ScreeningWorkbenchPage'));

/** Keep strategy screening intact while adding a Python-only discovery view. */
export default function ScreeningWorkspacePage() {
  const [search] = useSearchParams();
  const view = search.get('view') ?? 'workbench';
  const {language} = useUiLanguage();
  return <>
    <div className="mx-auto flex w-full max-w-[1440px] flex-wrap gap-2 px-4 pt-4 md:px-6">
      {[['workbench','条件选股','Condition screening'],['classic','经典策略','Classic strategies'],['radar','强势股雷达','Strength radar']].map(([key,zh,en])=><Link key={key} to={key==='workbench'?'/screening':`/screening?view=${key}`} aria-current={view===key?'page':undefined} className={`rounded-xl border px-4 py-2 text-sm ${view===key?'border-cyan/30 bg-cyan/10 text-cyan':'border-white/10 text-secondary-text'}`}>{language==='zh'?zh:en}</Link>)}
    </div>
    <Suspense fallback={<PageLoadingFallback/>}>{view==='radar'?<StrengthRadarPage/>:view==='classic'?<StockScreeningPage/>:<ScreeningWorkbenchPage/>}</Suspense>
  </>;
}
