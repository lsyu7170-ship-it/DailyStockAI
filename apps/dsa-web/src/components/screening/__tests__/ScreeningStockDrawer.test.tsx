import {render,screen,fireEvent,waitFor} from '@testing-library/react';
import {describe,it,expect,vi,beforeEach} from 'vitest';
import {UiLanguageProvider} from '../../../contexts/UiLanguageContext';
import {ScreeningStockDrawer} from '../ScreeningStockDrawer';
import {ScreeningResults} from '../ScreeningResults';
import {detailRow,defaultScreeningFilters,workbenchApi} from '../../../api/screeningWorkbench';
import {historyApi} from '../../../api/history';
import {analysisApi} from '../../../api/analysis';
vi.mock('../../../api/history',()=>({historyApi:{getList:vi.fn(),getMarkdown:vi.fn()}}));
vi.mock('../../../api/analysis',()=>({analysisApi:{getTasks:vi.fn(),analyzeAsync:vi.fn(),getStatus:vi.fn()},DuplicateTaskError:class extends Error{}}));
vi.mock('../../../api/screeningWorkbench',async importOriginal=>({...await importOriginal<typeof import('../../../api/screeningWorkbench')>(),workbenchApi:{detail:vi.fn()}}));
vi.mock('../../../api/chart',()=>({loadChart:vi.fn().mockResolvedValue({data:[],source:'test fixture',warnings:[]})}));
vi.mock('../../charts/KlineCharts',()=>({default:()=> <div>测试图表组件</div>}));
const row=detailRow({code:'600519',name:'单元测试股票',technical_signals:['ma5_gt_ma10']});
const report={id:8,queryId:'report-query',stockCode:row.code,stockName:row.name,createdAt:'2026-10-09',reportType:'full' as const};
function show(){return render(<UiLanguageProvider><ScreeningStockDrawer row={row} result={{status:'completed',task_id:'a'.repeat(32),rows:[row],filters:defaultScreeningFilters}} onClose={vi.fn()}/></UiLanguageProvider>);}
beforeEach(()=>{
  vi.clearAllMocks();
  vi.mocked(historyApi.getList).mockResolvedValue({items:[report],total:1,page:1,limit:20});
  vi.mocked(historyApi.getMarkdown).mockResolvedValue('已有真实报告的测试替身');
  vi.mocked(analysisApi.getTasks).mockResolvedValue({tasks:[],total:0,pending:0,processing:0});
  vi.mocked(workbenchApi.detail).mockResolvedValue({task_id:'a'.repeat(32),row,filters:defaultScreeningFilters,evidence:[{condition:'MA5高于MA10',actual:'10 / 9',threshold:'MA5 > MA10',satisfied:true,basis:'测试日K'}]});
});
describe('screening unified drawer',()=>{
  it('viewing reports performs no analysis submission',async()=>{
    vi.mocked(historyApi.getList).mockResolvedValueOnce({items:[{...report,stockCode:'600519.SH'}],total:1,page:1,limit:20});
    show();await screen.findByText('已有真实报告的测试替身');
    expect(analysisApi.analyzeAsync).not.toHaveBeenCalled();
    expect(screen.getAllByText(/10 \/ 9/).length).toBeGreaterThan(0);
    expect(screen.queryByText('ma5_gt_ma10')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button',{name:'刷新已有报告'}));
    await waitFor(()=>expect(historyApi.getList).toHaveBeenCalledTimes(2));
    expect(analysisApi.analyzeAsync).not.toHaveBeenCalled();
  });
  it('explicit generation is deduplicated and opens the matching completed report',async()=>{
    vi.mocked(analysisApi.analyzeAsync).mockResolvedValue({taskId:'single-task',status:'pending'});
    vi.mocked(analysisApi.getStatus).mockResolvedValue({taskId:'single-task',status:'completed',result:{queryId:'report-query',stockCode:row.code,stockName:row.name,createdAt:report.createdAt,report:{} as never}});
    show();await screen.findByText('已有真实报告的测试替身');
    const button=screen.getByRole('button',{name:'生成新AI报告'});fireEvent.click(button);fireEvent.click(button);
    await waitFor(()=>expect(analysisApi.getStatus).toHaveBeenCalledWith('single-task'));
    expect(analysisApi.analyzeAsync).toHaveBeenCalledTimes(1);
    await waitFor(()=>expect(historyApi.getMarkdown).toHaveBeenCalledTimes(2));
  });
  it('both name/code and existing report buttons select the same row without navigation',()=>{
    const open=vi.fn();render(<ScreeningResults rows={[row]} busyCode={null} onWatch={vi.fn()} onOpen={open}/>);
    fireEvent.click(screen.getAllByRole('button',{name:/单元测试股票.*600519/})[0]);
    fireEvent.click(screen.getAllByRole('button',{name:'查看已有报告'})[0]);
    expect(open).toHaveBeenNthCalledWith(1,row);expect(open).toHaveBeenNthCalledWith(2,row);
  });
});
