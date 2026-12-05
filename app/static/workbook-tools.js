/** Pure operations on the pinned spreadsheet renderer's data; never changes the source workbook. */
(()=>{
const clone=value=>structuredClone(value);
function columnName(index){let name='';for(let n=index+1;n>0;n=Math.floor((n-1)/26))name=String.fromCharCode(65+(n-1)%26)+name;return name;}
const text=cell=>String(cell?.text??'').trim();
function numeric(value){
  if(typeof value==='number')return Number.isFinite(value)?value:null;
  const raw=String(value??'').trim();
  if(raw.includes(',')&&!/^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?%?$/.test(raw))return null;
  if(!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?$/.test(raw.replaceAll(',','')))return null;
  // Keep long identifiers and leading-zero codes out of numeric calculations.
  if(/^0\d/.test(raw)||raw.replace(/\D/g,'').length>15)return null;
  const n=Number(raw.replaceAll(',','').replace('%',''));return Number.isFinite(n)?n/(raw.endsWith('%')?100:1):null;
}
function cellRows(sheet){return Object.keys(sheet.rows||{}).filter(key=>/^\d+$/.test(key)&&Object.values(sheet.rows[key].cells||{}).some(cell=>text(cell)!=='' )).map(Number).sort((a,b)=>a-b);}
function headerDepth(sheet){
  let depth=1;
  for(const [row,data] of Object.entries(sheet.rows||{})){
    if(Number(row)!==0)continue;
    for(const cell of Object.values(data.cells||{}))if(cell.merge)depth=Math.max(depth,cell.merge[0]+1);
  }
  return Math.min(depth,20);
}
function workbookColumns(sheet,headerRows=1){
  const indexes=new Set();for(const ri of cellRows(sheet))for(const ci of Object.keys(sheet.rows[ri].cells||{}))if(text(sheet.rows[ri].cells[ci]))indexes.add(Number(ci));
  return [...indexes].sort((a,b)=>a-b).map(index=>{
    const labels=[];for(let row=0;row<headerRows;row++){const value=text(sheet.rows?.[row]?.cells?.[index]);if(value&&!labels.includes(value))labels.push(value);}
    return {index,label:columnName(index)+(labels.length?' · '+labels.join(' / '):'')};
  });
}
function matches(cell,filter){
  const raw=text(cell),value=String(filter.value??'').trim();
  switch(filter.operator){
    case 'contains':return raw.toLocaleLowerCase().includes(value.toLocaleLowerCase());
    case 'eq':return raw===value;
    case 'empty':return raw==='';
    case 'notEmpty':return raw!=='';
    case 'gt':case 'gte':case 'lt':case 'lte':{
      const a=numeric(cell?.text),b=numeric(value);if(b===null)throw new Error('比较条件请输入有效数字');
      return a!==null&&({gt:a>b,gte:a>=b,lt:a<b,lte:a<=b}[filter.operator]);
    }
    default:throw new Error('不支持的筛选条件');
  }
}
function transformWorksheet(source,{headerRows=1,filters=[],sort=null}={}){
  if(!Number.isInteger(headerRows)||headerRows<1||headerRows>100)throw new Error('表头行数需为 1 至 100');
  for(const f of filters)if(['gt','gte','lt','lte'].includes(f.operator)&&numeric(f.value)===null)throw new Error('比较条件请输入有效数字');
  const sheet=clone(source),all=cellRows(source).filter(row=>row>=headerRows);
  if(!filters.length&&!sort)return {sheet,visibleRows:all.length,totalRows:all.length};
  if((filters.length||sort)&&all.some(row=>Object.values(source.rows[row].cells||{}).some(cell=>(cell.merge?.[0]||0)>0)))throw new Error('数据区域包含跨行合并单元格，请下载后在 Excel 中筛选或排序，避免拆分合并内容');
  const rows=all.filter(row=>filters.every(filter=>matches(source.rows[row].cells?.[filter.column],filter)));
  if(sort)rows.sort((a,b)=>{
    const av=source.rows[a].cells?.[sort.column]?.text,bv=source.rows[b].cells?.[sort.column]?.text,an=numeric(av),bn=numeric(bv);
    const compared=an!==null&&bn!==null?an-bn:String(av??'').localeCompare(String(bv??''),'zh-CN',{numeric:true});
    return (sort.direction==='desc'?-compared:compared)||a-b;
  });
  const mapping=new Map();sheet.rows={len:Math.max(30,headerRows+rows.length)};
  for(let row=0;row<headerRows;row++)if(source.rows[row]){sheet.rows[row]=clone(source.rows[row]);mapping.set(row,row);}
  rows.forEach((row,index)=>{const target=headerRows+index;mapping.set(row,target);sheet.rows[target]=clone(source.rows[row]);});
  // Rebuild merged ranges from cell anchors so moved horizontal merges follow their records.
  sheet.merges=[];
  for(const [oldRow,newRow] of mapping){for(const [column,cell] of Object.entries(source.rows[oldRow]?.cells||{})){
    if(!cell.merge)continue;const [down,across]=cell.merge;
    if(down&&oldRow+down>=headerRows&&oldRow<headerRows)throw new Error('表头行数不能拆分合并单元格');
    sheet.merges.push(`${columnName(Number(column))}${newRow+1}:${columnName(Number(column)+across)}${newRow+down+1}`);
  }}
  // Formulas have cached displayed results in this read-only renderer; do not evaluate workbook code.
  return {sheet,visibleRows:rows.length,totalRows:all.length};
}
function selectionStats(sheet,range){
  const values=[];let count=0;
  const sri=range.sri<0?0:range.sri,eri=range.eri<0?Infinity:range.eri,sci=range.sci<0?0:range.sci,eci=range.eci<0?Infinity:range.eci;
  for(const key of Object.keys(sheet.rows||{})){
    const row=Number(key);if(!Number.isInteger(row)||row<sri||row>eri)continue;
    for(const [ci,cell] of Object.entries(sheet.rows[key].cells||{})){
      if(Number(ci)<sci||Number(ci)>eci||!text(cell))continue;count++;
      const n=numeric(cell.text);if(n!==null)values.push(n);
    }
  }
  let sum=0,min=null,max=null;for(const value of values){sum+=value;min=min===null?value:Math.min(min,value);max=max===null?value:Math.max(max,value);}
  return {count,numericCount:values.length,sum,average:values.length?sum/values.length:null,min,max};
}
/** Tab-separated clipboard text from the displayed sheet, with spreadsheet-compatible cell quoting. */
function selectionText(sheet,range){
  if(!range)return '';
  let lastRow=0,lastColumn=0;
  for(const ri of cellRows(sheet)){
    lastRow=Math.max(lastRow,ri);
    for(const ci of Object.keys(sheet.rows[ri].cells||{}))lastColumn=Math.max(lastColumn,Number(ci));
  }
  const sri=range.sri<0?0:range.sri,sci=range.sci<0?0:range.sci;
  const eri=range.sri<0||range.eri<0?lastRow:range.eri,eci=range.sci<0||range.eci<0?lastColumn:range.eci;
  const lines=[];
  for(let row=sri;row<=eri;row++){
    const cells=[];
    for(let col=sci;col<=eci;col++){
      const value=String(sheet.rows?.[row]?.cells?.[col]?.text??'');
      cells.push(/[\t\r\n"]/u.test(value)?'"'+value.replaceAll('"','""')+'"':value);
    }
    lines.push(cells.join('\t'));
  }
  return lines.join('\n');
}
globalThis.scuWorkbookTools={columnName,headerDepth,workbookColumns,transformWorksheet,selectionStats,selectionText};
})();
