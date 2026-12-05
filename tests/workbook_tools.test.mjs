import assert from 'node:assert/strict';
import test from 'node:test';
import {columnName,headerDepth,workbookColumns,transformWorksheet,selectionStats} from '../app/static/workbook-tools.mjs';
const sheet=()=>({name:'成绩',rows:{len:30,0:{cells:{0:{text:'姓名',merge:[1,0]},1:{text:'成绩',merge:[0,1]}}},1:{cells:{1:{text:'数学'},2:{text:'英语'}}},2:{cells:{0:{text:'张三'},1:{text:80},2:{text:90}}},3:{cells:{0:{text:'李四'},1:{text:60},2:{text:85}}},4:{cells:{0:{text:'王五'},1:{text:95},2:{text:80}}}},cols:{len:20},merges:['A1:A2','B1:C1'],styles:[]});
test('recognizes merged headers and derives usable column names without including empty padding',()=>{
 assert.equal(headerDepth(sheet()),2);assert.equal(columnName(26),'AA');
 const columns=workbookColumns(sheet(),2);assert.equal(columns.length,3);assert.equal(columns[1].label,'B · 成绩 / 数学');
});
test('combines column filters and numeric sorting while preserving headers and immutable source',()=>{
 const s=sheet(),original=JSON.stringify(s);
 const result=transformWorksheet(s,{headerRows:2,filters:[{column:1,operator:'gte',value:'70'},{column:0,operator:'contains',value:'王'}],sort:{column:1,direction:'desc'}});
 assert.equal(result.visibleRows,1);assert.equal(result.totalRows,3);assert.equal(result.sheet.rows[2].cells[0].text,'王五');assert.deepEqual(result.sheet.merges,s.merges);assert.equal(JSON.stringify(s),original);
 const sorted=transformWorksheet(s,{headerRows:2,sort:{column:1,direction:'desc'}});assert.deepEqual([2,3,4].map(r=>sorted.sheet.rows[r].cells[1].text),[95,80,60]);
});
test('filtering handles empty values and rejects invalid numeric thresholds',()=>{
 const s=sheet();s.rows[3].cells[2].text='';
 assert.equal(transformWorksheet(s,{headerRows:2,filters:[{column:2,operator:'empty',value:''}]}).visibleRows,1);
 assert.throws(()=>transformWorksheet(s,{headerRows:2,filters:[{column:1,operator:'gt',value:'abc'}]}),/数字/);
});
test('remaps horizontal merges and refuses to split merged data rows',()=>{
 const s=sheet();s.merges.push('A3:B3');s.rows[2].cells[0].merge=[0,1];
 const result=transformWorksheet(s,{headerRows:2,sort:{column:2,direction:'asc'}});assert.ok(result.sheet.merges.includes('A5:B5'));
 s.merges.push('A4:A5');s.rows[3].cells[0].merge=[1,0];assert.throws(()=>transformWorksheet(s,{headerRows:2,filters:[{column:1,operator:'gt',value:'70'}]}),/合并/);
});
test('selection statistics use displayed values, skip empty/formula-error cells and count numeric zeros',()=>{
 const s=sheet();s.rows[3].cells[1].text=0;s.rows[4].cells[1].text='#DIV/0!';
 const stats=selectionStats(s,{sri:2,sci:1,eri:4,eci:1});
 assert.equal(stats.count,3);assert.equal(stats.numericCount,2);assert.equal(stats.sum,80);assert.equal(stats.average,40);assert.equal(stats.min,0);assert.equal(stats.max,80);
 const all=selectionStats(s,{sri:-1,sci:1,eri:-1,eci:1});assert.equal(all.sum,80);
});

test('reset restores the exact source layout including blank rows and spanning merges',()=>{
 const s=sheet();s.rows[8]=s.rows[4];delete s.rows[4];
 assert.deepEqual(transformWorksheet(s,{headerRows:1}).sheet,s);
});
test('numeric statistics distinguish grouped numbers, percentages and identifiers',()=>{
 const s={rows:{0:{cells:Object.fromEntries(['1,234.50','50%','0012','1234567890123456','1,2'].map((text,index)=>[index,{text}]))}}};
 const stats=selectionStats(s,{sri:0,sci:0,eri:0,eci:4});
 assert.equal(stats.count,5);assert.equal(stats.numericCount,2);assert.equal(stats.sum,1235);
});
