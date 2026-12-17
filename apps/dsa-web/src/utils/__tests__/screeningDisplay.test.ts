import {describe,it,expect} from 'vitest';
import {sameFilters,signalName,filterDescription,safeUserError} from '../screeningDisplay';
import {defaultScreeningFilters} from '../../api/screeningWorkbench';
import {dataStatus} from '../dataStatus';
import {readableAdvice} from '../readableAdvice';
describe('screening result provenance',()=>{
  it('compares values irrespective of object insertion order and checkbox ordering',()=>{
    expect(sameFilters({mode:'x',boards:['sz_main','sh_main']},{boards:['sh_main','sz_main'],mode:'x'})).toBe(true);
    expect(sameFilters({price_min:10},{price_min:11})).toBe(false);
  });
  it('does not expose internal signal names or validator links',()=>{
    expect(signalName('ma5_gt_ma10')).toBe('MA5高于MA10');
    expect(filterDescription({...defaultScreeningFilters,conditions:['ma5_gt_ma10']})).toContain('MA5高于MA10');
    expect(safeUserError('ValidationError https://errors.pydantic.dev')).not.toContain('pydantic');
  });
});
describe('honest data status',()=>{
  it('distinguishes absent detection, failed, unconfigured, stale',()=>{
    expect(dataStatus('unknown').label).toBe('尚未检测');
    expect(dataStatus('unavailable').label).toBe('检测失败');
    expect(dataStatus('unknown',{configured:false}).label).toBe('未配置');
    expect(dataStatus('ok',{stale:true}).label).toBe('数据过期');
  });
});
describe('structured advice',()=>{
  it('renders JSON string arrays as readable bullet text and preserves literal XSS as text',()=>{
    const result=readableAdvice('["量能不足","跌破支撑"]');expect(result).toBe('• 量能不足\n• 跌破支撑');
    expect(readableAdvice({reason:'<script>x</script>'})).toBe('依据：<script>x</script>');
  });
});
