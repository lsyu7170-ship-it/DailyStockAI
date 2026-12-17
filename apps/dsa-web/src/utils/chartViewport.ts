export type ChartRange = { start: number; end: number };
export function clampChartRange(start: number, size: number, total: number): ChartRange {
  const count = Math.max(1, Math.min(total, Math.round(size)));
  const first = Math.max(0, Math.min(total - count, Math.round(start)));
  return { start: first, end: first + count - 1 };
}
export function zoomChartRange(range: ChartRange, factor: number, total: number, anchor = 0.5): ChartRange {
  const size = range.end - range.start + 1;
  const next = Math.min(total, Math.max(Math.min(12, total), Math.round(size * factor)));
  return clampChartRange(range.start + (size - next) * anchor, next, total);
}
