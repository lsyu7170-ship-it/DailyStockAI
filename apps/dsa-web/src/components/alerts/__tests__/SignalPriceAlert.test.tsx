import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import SignalPriceAlert from '../SignalPriceAlert';
import type { DecisionSignalItem } from '../../../types/decisionSignals';
const mocks=vi.hoisted(()=>({get:vi.fn(),post:vi.fn()}));
vi.mock('../../../api',()=>({default:mocks}));
const item={id:7,stockCode:'600519',market:'cn',status:'active'} as DecisionSignalItem;
const preview={signal_status:'active',options:[{field:'stop_loss',label:'止损价格下破观察',price:90,direction:'below'}],rules:[],rules_total:0,manual_observation:'缩量站稳，人工观察',warning:'核对原始价格口径',monitor:{state:'unknown',message:'轮询状态未知'}};
function mount(){render(<MemoryRouter><SignalPriceAlert item={item}/></MemoryRouter>);}
beforeEach(()=>{vi.clearAllMocks();mocks.get.mockResolvedValue({data:preview});mocks.post.mockResolvedValue({data:{created:true,rule:{id:1,parameters:{price:90,direction:'below'},enabled:true,linked_signal_status:'active'}}});});
describe('confirmed signal price alerts',()=>{
  it('opening only reads a draft; saving requires explicit confirmation',async()=>{
    mount();expect(mocks.get).not.toHaveBeenCalled();expect(mocks.post).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button',{name:/创建价格告警/}));
    await screen.findByDisplayValue('90');expect(mocks.post).not.toHaveBeenCalled();
    expect(screen.getByRole('button',{name:'确认保存价格告警'})).toBeDisabled();
    fireEvent.click(screen.getByLabelText(/我已核对股票/));
    fireEvent.click(screen.getByRole('button',{name:'确认保存价格告警'}));
    await waitFor(()=>expect(mocks.post).toHaveBeenCalledTimes(1));
    expect(mocks.post).toHaveBeenCalledWith('/api/v1/alerts/from-signal/7',expect.objectContaining({confirmed:true,field:'stop_loss',price:90,direction:'below'}));
    expect(await screen.findByText(/已保存价格告警/)).toBeInTheDocument();
  });
  it('locks duplicate clicks during a pending save and resets confirmation on editing',async()=>{
    let complete:(value:unknown)=>void=()=>{};mocks.post.mockImplementation(()=>new Promise(resolve=>{complete=resolve;}));
    mount();fireEvent.click(screen.getByRole('button',{name:/创建价格告警/}));await screen.findByDisplayValue('90');
    fireEvent.click(screen.getByLabelText(/我已核对股票/));fireEvent.change(screen.getByLabelText('价格阈值'),{target:{value:'91'}});
    expect(screen.getByRole('button',{name:'确认保存价格告警'})).toBeDisabled();fireEvent.click(screen.getByLabelText(/我已核对股票/));
    const button=screen.getByRole('button',{name:'确认保存价格告警'});fireEvent.click(button);fireEvent.click(button);
    expect(mocks.post).toHaveBeenCalledTimes(1);complete({data:{created:false,rule:{id:1,parameters:{price:91,direction:'below'},enabled:false,linked_signal_status:'active'}}});
    expect(await screen.findByText(/相同关联价格规则已存在/)).toBeInTheDocument();
  });
  it('expired advice retains existing user rules and cannot save a new rule',async()=>{
    mocks.get.mockResolvedValue({data:{...preview,signal_status:'expired',rules:[{id:2,parameters:{price:90,direction:'below'},enabled:true,linked_signal_status:'expired'}]}});
    mount();fireEvent.click(screen.getByRole('button',{name:/创建价格告警/}));await screen.findByDisplayValue('90');
    expect(screen.getByText(/已有规则保持原状态/)).toBeInTheDocument();expect(screen.getByText(/规则 #2/)).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/我已核对股票/));expect(screen.getByRole('button',{name:'确认保存价格告警'})).toBeDisabled();expect(mocks.post).not.toHaveBeenCalled();
  });
});
