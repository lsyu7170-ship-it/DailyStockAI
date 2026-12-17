import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import DataQualityStatus, { qualityState } from '../DataQualityStatus';
import { signalDataQuality } from '../../../utils/signalDataQuality';
import type { DecisionSignalItem } from '../../../types/decisionSignals';
describe('evidence-based data states',()=>{
  it('missing dates remain unknown even with a good quality score or report creation time',()=>{
    const facts=signalDataQuality({createdAt:'2026-10-12T10:00:00',dataQualitySummary:{level:'good'}} as DecisionSignalItem);
    expect(qualityState(facts)).toBe('unknown');render(<DataQualityStatus facts={facts}/>);
    expect(screen.getByText('状态未知')).toBeInTheDocument();expect(screen.getByText(/来源未提供/)).toBeInTheDocument();
  });
  it('uses actual cutoff dates, not fetch dates, and preserves unavailable states',()=>{
    expect(qualityState({state:'available',asOf:'2026-10-08',source:'fixture',expectedDate:'2026-10-09'})).toBe('stale');
    expect(qualityState({state:'missing',asOf:'2026-10-12',source:'fixture'})).toBe('missing');
    expect(qualityState({state:'available',asOf:'2026-10-09',source:'fixture',expectedDate:'2026-10-09'})).toBe('available');
  });
  it('keeps diagnostics collapsed and shows understandable impacts',()=>{
    render(<DataQualityStatus facts={{state:'failed',impact:'旧值保留，触发是否满足未知',diagnostics:{code:'fixture_error'}}}/>);
    expect(screen.getByText('获取失败')).toBeInTheDocument();expect(screen.getByText('旧值保留，触发是否满足未知')).toBeInTheDocument();
    expect(screen.getByText('技术诊断').closest('details')).not.toHaveAttribute('open');
  });
});
