import { describe, expect, it } from 'vitest';
import { clampChartRange, zoomChartRange } from '../chartViewport';
describe('chart viewport',()=>{
 it('keeps a dragged viewport inside available history',()=>{
  expect(clampChartRange(-10,30,100)).toEqual({start:0,end:29});
  expect(clampChartRange(95,30,100)).toEqual({start:70,end:99});
 });
 it('retains the latest bar when zoom is anchored on the right',()=>{
  expect(zoomChartRange({start:50,end:99},0.5,100,1)).toEqual({start:75,end:99});
 });
 it('never requests beyond short history or below minimum zoom',()=>{
  expect(zoomChartRange({start:0,end:4},0.1,5)).toEqual({start:0,end:4});
  expect(zoomChartRange({start:0,end:49},10,50)).toEqual({start:0,end:49});
 });
});
