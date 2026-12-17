/** Model text occasionally contains JSON strings. Render values as text, never HTML. */
export function readableAdvice(value:unknown,depth=0):string {
  if(value==null||depth>6)return '';
  if(typeof value==='string'){
    const text=value.trim();
    if(text.startsWith('[')||text.startsWith('{')){try{return readableAdvice(JSON.parse(text),depth+1);}catch{/* Keep genuine prose. */}}
    return text;
  }
  if(Array.isArray(value))return value.map(v=>readableAdvice(v,depth+1)).filter(Boolean).map(v=>`• ${v}`).join('\n');
  if(typeof value==='object'){
    const names:Record<string,string>={condition:'条件',reason:'依据',risk:'风险',message:'说明',source:'来源',date:'日期',data_date:'数据日期',dataDate:'数据日期',threshold:'阈值',actual:'实际值',value:'值',status:'状态',summary:'摘要',description:'说明',type:'类型',title:'标题'};
    return Object.entries(value).map(([k,v])=>`${names[k]??'说明'}：${readableAdvice(v,depth+1)}`).join('\n');
  }
  return String(value);
}
