import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import '../app/static/workbook-tools.mjs';

const source=readFileSync(new URL('../app/static/excel-preview-frame.js',import.meta.url),'utf8');
function fixture(){
  class Element extends EventTarget{
    constructor(){super();this.textContent='';this.value='';this.disabled=false;this.style={};this.options=[];this.classList={contains:name=>this.className===name};}
    closest(){return this.input?this:null;}
    replaceChildren(){}
    contains(){return false;}
    setAttribute(){}
    focus(){doc.activeElement=this;}
    select(){this.focus();}
    append(){}
    remove(){}
  }
  const nodes=new Map(),$=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);};
  const doc=new EventTarget(),win=new EventTarget();doc.activeElement=null;doc.body=new Element();doc.getElementById=$;
  doc.createElement=tag=>{const node=new Element();node.input=tag==='textarea';return node;};
  doc.createDocumentFragment=()=>new Element();
  let clipboard='',options;
  const parent={postMessage(){}},sheet={name:'Sheet',rows:{0:{cells:{0:{text:'姓名'},1:{text:'得分'}}},1:{cells:{0:{text:'小明'},1:{text:0}}}}};
  const renderer={xs:{sheet:{reload(){}},bottombar:{swapFunc(){}}},async preview(){options.transformData([sheet,sheet]);},destroy(){}};
  const copy=target=>{
    const event=new Event('copy',{cancelable:true});event.clipboardData={setData:(type,value)=>{assert.equal(type,'text/plain');clipboard=value;}};
    (target||doc.body).dispatchEvent(event);
    // EventTarget has no DOM bubbling, so deliver the event to the document explicitly.
    if(target)Object.defineProperty(event,'target',{value:target});doc.dispatchEvent(event);return event;
  };
  doc.execCommand=()=>{copy(doc.activeElement);return true;};
  vm.runInNewContext(source,{document:doc,parent,location:{hash:'#test'},Element,Intl,structuredClone,
    scuWorkbookTools:globalThis.scuWorkbookTools,scuPreviewGestures:{bindPreviewGestures:()=>()=>{}},
    jsPreviewExcel:{init:(_node,config)=>{options=config;return renderer;}},
    ResizeObserver:class{observe(){}disconnect(){}},requestAnimationFrame:()=>1,cancelAnimationFrame(){},addEventListener:win.addEventListener.bind(win)});
  return {$,doc,renderer,copy,get clipboard(){return clipboard;},get options(){return options;},async load(){const e=new Event('message');e.source=parent;e.data={channel:'test',type:'workbook',bytes:new ArrayBuffer(0)};win.dispatchEvent(e);await new Promise(resolve=>setImmediate(resolve));}};
}
test('read-only workbook copies selected cells, retains zero and leaves filter input copying native',async()=>{
  const f=fixture();await f.load();
  assert.equal(f.copy().defaultPrevented,false);
  f.options.cellsSelected({startRowIndex:0,startColumnIndex:0,endRowIndex:1,endColumnIndex:1});
  assert.equal(f.copy().defaultPrevented,true);assert.equal(f.clipboard,'姓名\t得分\n小明\t0');
  const input=f.$('filter-value');input.input=true;
  assert.equal(f.copy(input).defaultPrevented,false);
});
test('copy button supplies the selection through the sandbox-compatible native copy command',async()=>{
  const f=fixture();await f.load();f.options.cellSelected({rowIndex:1,columnIndex:0});
  f.$('copy-selection').dispatchEvent(new Event('click'));
  assert.equal(f.clipboard,'小明');assert.equal(f.$('copy-status').textContent,'已复制');
});
test('changing the worksheet clears stale copy selection',async()=>{
  const f=fixture();await f.load();f.options.cellSelected({rowIndex:1,columnIndex:0});
  f.renderer.xs.bottombar.swapFunc(1);
  assert.equal(f.$('copy-selection').disabled,true);assert.equal(f.copy().defaultPrevented,false);
});
