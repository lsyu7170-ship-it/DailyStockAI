import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import DailyTodos from '../DailyTodos';
const mocks=vi.hoisted(()=>({get:vi.fn()}));
vi.mock('../../../api/dailyWorkflow',()=>({getDailyWorkflow:mocks.get}));
beforeEach(()=>vi.clearAllMocks());
describe('daily queue',()=>{
  it('offers direct links and never treats an empty group as normal',async()=>{
    mocks.get.mockResolvedValue({items:[{id:'1',category:'update',title:'报告待更新',reason:'没有可验证行情日期',unknown:true,quality:{state:'unknown'},links:[{label:'查看已有报告',href:'/?reportId=9'}]}],total:1,readAt:'fixture',scope:'只读已保存数据',signalCount:0,diagnostics:[]});
    render(<MemoryRouter><DailyTodos/></MemoryRouter>);
    await screen.findByText('只读已保存数据');expect(screen.getByText(/不代表没有风险/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button',{name:/待更新/}));expect(screen.getByText('判断未知')).toBeInTheDocument();expect(screen.getByRole('link',{name:/查看已有报告/})).toHaveAttribute('href','/?reportId=9');
  });
  it('failure is unknown instead of zero-risk success',async()=>{
    mocks.get.mockRejectedValue(new Error('fixture timeout'));render(<MemoryRouter><DailyTodos/></MemoryRouter>);
    expect(await screen.findByText('获取失败')).toBeInTheDocument();expect(screen.getByText(/风险及触发状态未知/)).toBeInTheDocument();
  });
});
