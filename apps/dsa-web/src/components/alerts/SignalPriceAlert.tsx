import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import apiClient from '../../api';
import { toCamelCase } from '../../api/utils';
import type { DecisionSignalItem } from '../../types/decisionSignals';
import type { AlertRuleItem } from '../../types/alerts';
import { readableAdvice } from '../../utils/readableAdvice';
interface Preview {signalStatus: string; options: {field: string; label: string; price: number; direction: 'above' | 'below'}[]; rules: AlertRuleItem[]; rulesTotal: number; manualObservation?: string; warning: string; monitor: {message: string; lastCheckAt?: string; state: string}}
export default function SignalPriceAlert({item}: {item: DecisionSignalItem}) {
  const [open, setOpen] = useState(false), [preview, setPreview] = useState<Preview | null>(null);
  const [field, setField] = useState(''), [price, setPrice] = useState(''), [direction, setDirection] = useState<'above' | 'below'>('below');
  const [confirmed, setConfirmed] = useState(false), [enabled, setEnabled] = useState(true), [busy, setBusy] = useState(false), [message, setMessage] = useState('');
  const lock = useRef(false);
  const select = useCallback((option: Preview['options'][number]) => {setField(option.field);setPrice(String(option.price));setDirection(option.direction);setConfirmed(false);}, []);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    apiClient.get(`/api/v1/alerts/from-signal/${item.id}`, {signal: controller.signal}).then(response => {
      const data = toCamelCase<Preview>(response.data);setPreview(data);if(data.options[0])select(data.options[0]);
    }).catch(() => {if (!controller.signal.aborted) setMessage('告警预填读取失败，状态未知；请关闭后重试。');});
    return () => controller.abort();
  }, [open, item.id, select]);
  const save = async () => {
    if (lock.current || !confirmed || !field || !Number.isFinite(Number(price)) || Number(price) <= 0) return;
    lock.current = true;setBusy(true);setMessage('');
    try {
      const response = await apiClient.post(`/api/v1/alerts/from-signal/${item.id}`, {confirmed: true,field,price: Number(price),direction,enabled,name: `${item.stockCode} 建议#${item.id}价格观察`});
      const result = toCamelCase<{created: boolean; rule: AlertRuleItem}>(response.data);
      setPreview(current => current ? {...current, rules: [...current.rules.filter(row => row.id !== result.rule.id), result.rule]} : current);
      setMessage(result.created ? '已保存价格告警。规则启用不等于监控已经运行，请核对下方状态。' : '相同关联价格规则已存在，未重复创建或自动启用。');setConfirmed(false);
    } catch {setMessage('保存失败：建议可能已过期或条件无效；规则状态未知，请重试读取，勿重复提交。');}
    finally {lock.current = false;setBusy(false);}
  };
  return <section className="rounded-xl border border-cyan/20 p-3">
    <button className="btn-secondary px-3 py-2 text-sm" onClick={() => {setOpen(value => !value);setMessage('');}}>{open ? '收起价格告警' : '创建价格告警 / 查看关联规则'}</button>
    {open ? <div className="mt-3 space-y-3 text-xs leading-6">
      <p>关联建议 #{item.id} · {item.stockCode} · {item.market.toUpperCase()} · 仅转换明确固定价，不自动下单。</p>
      {preview ? <><p className="text-secondary-text">{preview.warning}</p><p>监控：{preview.monitor.message} · 最近轮询 {preview.monitor.lastCheckAt || '未知'}</p>
        {preview.signalStatus !== 'active' ? <p role="alert" className="text-amber-500">建议已过期、失效或非活动，禁止直接新建；已有规则保持原状态，请人工核对。</p> : null}
        {preview.options.length ? <div className="space-y-3"><label className="block">预填字段 <select className="ml-2 max-w-full rounded bg-card p-2" value={field} onChange={event => {const option=preview.options.find(row => row.field===event.target.value);if(option)select(option);}}>{preview.options.map(option => <option key={option.field} value={option.field}>{option.label}</option>)}</select></label>
          <div className="flex flex-wrap gap-3"><label>价格阈值 <input aria-label="价格阈值" className="ml-2 w-28 rounded border border-white/20 bg-transparent p-2" type="number" min="0" step="any" value={price} onChange={event => {setPrice(event.target.value);setConfirmed(false);}}/></label><label>方向 <select aria-label="告警方向" className="ml-2 rounded bg-card p-2" value={direction} onChange={event => {setDirection(event.target.value as 'above'|'below');setConfirmed(false);}}><option value="below">实时价低于阈值</option><option value="above">实时价高于阈值</option></select></label></div>
          <label className="block"><input type="checkbox" checked={enabled} onChange={event => {setEnabled(event.target.checked);setConfirmed(false);}}/> 保存后启用规则（需要后台监控）</label>
          <label className="block"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)}/> 我已核对股票、币种、原始价格口径、方向和建议有效期</label>
          <button className="btn-primary px-3 py-2" disabled={busy || !confirmed || preview.signalStatus !== 'active' || !Number.isFinite(Number(price)) || Number(price)<=0} onClick={() => void save()}>{busy ? '保存中…' : '确认保存价格告警'}</button></div> : <p className="text-amber-500">没有明确可执行价格字段，请保留为人工观察事项。</p>}
        {preview.manualObservation ? <details><summary>人工观察事项（不自动转换）</summary><p className="whitespace-pre-wrap break-words">{readableAdvice(preview.manualObservation)}</p></details> : null}
        <div>{preview.rules.map(rule => <p key={rule.id}>规则 #{rule.id} · {rule.parameters.direction === 'below' ? '低于' : '高于'} {rule.parameters.price} · {rule.enabled ? '已启用' : '未启用'} · 最近有记录的检查 {rule.lastRecordedCheckAt || '未知'}{rule.linkedSignalStatus !== 'active' ? ' · 关联建议非活动或未知，请复核，规则未自动删除' : ''}</p>)}</div>
        {preview.rulesTotal > 100 ? <p>仅展示前100条关联规则，请到告警中心查看完整列表。</p> : null}</> : <p>正在读取预填信息与关联状态…</p>}
      {message ? <p role="status" className="text-amber-500">{message}</p> : null}<div className="flex gap-3"><Link className="text-cyan" to="/alerts">打开告警中心 →</Link><Link className="text-cyan" to="/settings">监控设置 →</Link></div>
    </div> : null}
  </section>;
}
