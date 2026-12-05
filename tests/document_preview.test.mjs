import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

class Node extends EventTarget{
  constructor(tag='div',text='',classes=''){super();Object.assign(this,{tag,textContent:text,className:classes,children:[],style:{},dataset:{},attributes:{},clientWidth:1000,clientHeight:600,scrollLeft:0,scrollTop:0,open:false});this.classList={contains:name=>this.className.split(' ').includes(name),toggle:(name,on)=>{this.className=[...new Set(this.className.split(' ').filter(x=>x&&x!==name).concat(on?[name]:[]))].join(' ');},add:(...names)=>names.forEach(name=>this.classList.toggle(name,true))};}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this.children=nodes;}
  setAttribute(name,value){this.attributes[name]=value;}
  querySelector(selector){return this.children.find(child=>selector==='.icon-button'&&child.classList.contains('icon-button'))||this.children.map(child=>child.querySelector?.(selector)).find(Boolean)||null;}
  prepend(...nodes){this.children.unshift(...nodes);}
  contains(node){return node===this||this.children.some(child=>child.contains?.(node));}
  getBoundingClientRect(){return {left:100,top:80,bottom:680,width:900,height:600};}
  hasPointerCapture(){return false;}
  show(){this.open=true;}
  close(){this.open=false;this.dispatchEvent(new Event('close'));}
  remove(){this.removed=true;}
  focus(){}
}
const el=(...args)=>new Node(...args);
const windowSource=readFileSync(new URL('../app/static/preview-window.mjs',import.meta.url),'utf8').replace(/^import .*;$/gm,'').replaceAll('export function','function');
const gesturesSource=readFileSync(new URL('../app/static/preview-gestures-core.js',import.meta.url),'utf8').replaceAll('export function','function');
const pagesSource=readFileSync(new URL('../app/static/course-document-pages.mjs',import.meta.url),'utf8').replace(/^import .*;$/gm,'').replaceAll('export function','function');
function fixture(){
  const doc=new EventTarget();doc.body=el();doc.querySelector=()=>null;doc.createElement=()=>({getContext:()=>null});
  const win=new EventTarget();Object.assign(win,{innerWidth:1280,innerHeight:900,devicePixelRatio:1});
  const revoked=[],observers=[],resizeObservers=[];
  class Observer{constructor(callback){this.callback=callback;this.nodes=[];observers.push(this);}observe(node){this.nodes.push(node);}disconnect(){this.closed=true;}emit(){this.callback(this.nodes.map(target=>({target,isIntersecting:true})));}}
  class ResizeObserver{constructor(callback){this.callback=callback;resizeObservers.push(this);}observe(){}disconnect(){this.closed=true;}}
  const context=vm.createContext({el,window:win,document:doc,setTimeout,clearTimeout,Math,crypto:{randomUUID:()=>String(Math.random())},Event,AbortController,DOMException,IntersectionObserver:Observer,ResizeObserver,URL:{createObjectURL:()=>`blob:${Math.random()}`,revokeObjectURL:url=>revoked.push(url)}});
  vm.runInContext(gesturesSource,context);Object.assign(context,context.scuPreviewGestures);vm.runInContext(windowSource,context);context.button=context.previewControl;vm.runInContext(pagesSource,context);
  return {context,doc,win,revoked,observers,resizeObservers};
}
const tick=async()=>{for(let i=0;i<10;i++)await new Promise(resolve=>setImmediate(resolve));};
const click=node=>node.dispatchEvent(new Event('click'));
const response=count=>({ok:true,headers:new Map([['X-Page-Count',String(count)],['X-Page-Width','600'],['X-Page-Height','800']]),blob:async()=>({})});

test('preview windows expand and restore moved dimensions without blocking the page',()=>{
  const f=fixture(),view=f.context.previewWindow('原文');
  const expand=view.dialog.children[0].children[1];
  view.dialog.style.left='160px';view.dialog.style.width='740px';click(expand);
  assert.equal(view.dialog.classList.contains('is-expanded'),true);assert.equal(expand.textContent,'恢复窗口');
  click(expand);assert.equal(view.dialog.style.left,'160px');assert.equal(view.dialog.style.width,'740px');
  const escape=new Event('keydown',{cancelable:true});escape.key='Escape';f.doc.dispatchEvent(escape);
  assert.equal(view.dialog.open,false);assert.equal(view.dialog.removed,true);
});

const key=(doc,value)=>{const event=new Event('keydown',{cancelable:true});event.key=value;event.metaKey=true;doc.dispatchEvent(event);return event;};
test('source image uses standard zoom shortcuts without a separate toolbar and removes handlers on close',()=>{
  const f=fixture(),view=f.context.previewSourceImage('blob:authorized');
  const [viewport]=view.body.children;
  assert.equal(view.body.children.length,1);
  assert.equal(key(f.doc,'=').defaultPrevented,true);assert.equal(viewport.children[0].style.width,'120%');
  key(f.doc,'0');assert.equal(viewport.children[0].style.width,'100%');
  for(let n=0;n<12;n++)key(f.doc,'-');assert.equal(viewport.children[0].style.width,'50%');
  view.dialog.close();assert.equal(key(f.doc,'=').defaultPrevented,false);
});

test('document gesture zoom resizes all pages and refreshes visible raster resolution after settling',async()=>{
  const f=fixture(),container=el(),calls=[];
  const pages=f.context.mountDocumentPages(container,{name:'test.pdf',fetchPage:async(number,scale)=>{calls.push({number,scale});return response(2);}});
  await pages.ready;f.observers[0].emit();await tick();
  const [first,second]=container.children,initial=first.children[1].style.width;
  assert.equal(first.children[0].children.length,2);
  key(f.doc,'=');key(f.doc,'=');
  assert.ok(parseInt(first.children[1].style.width)>parseInt(initial));
  assert.equal(first.children[1].style.width,second.children[1].style.width);
  await new Promise(resolve=>setTimeout(resolve,200));await tick();
  assert.ok(calls.some(call=>call.number===1&&call.scale>1.35));
  key(f.doc,'0');assert.equal(first.children[1].style.width,initial);
  pages.dispose();assert.equal(f.observers[0].closed,true);assert.ok(f.revoked.length>=2);
  assert.equal(key(f.doc,'=').defaultPrevented,false);
});

test('closing a document aborts in-flight page requests and prevents queued pages from starting',async()=>{
  const f=fixture(),container=el(),signals=[];let calls=0;
  const pending=[];
  const pages=f.context.mountDocumentPages(container,{name:'many.pdf',fetchPage:async(_number,_scale,signal)=>{calls++;if(calls===1)return response(12);signals.push(signal);await new Promise(resolve=>pending.push(resolve));return response(12);}});
  await pages.ready;f.observers[0].emit();await tick();
  assert.equal(signals.length,3);pages.dispose();assert.ok(signals.every(signal=>signal.aborted));
  pending.forEach(resolve=>resolve());await tick();assert.equal(calls,4);
});


test('recording playback uses a nonmodal window and releases the player once on close',async()=>{
  const f=fixture(),mounted=[];let disposed=0;
  f.context.mountReplayPlayback=(video,controls,id)=>{mounted.push({video,controls,id});return ()=>disposed++;};
  const source=readFileSync(new URL('../app/static/live.js',import.meta.url),'utf8');
  vm.runInContext(source.slice(source.indexOf('async function playback(')),f.context);
  await f.context.playback({id:42},{title:'课堂回放'});
  const dialog=f.doc.body.children[0],video=mounted[0].video;
  assert.equal(dialog.open,true);assert.equal(dialog.attributes['aria-modal'],'false');
  assert.equal(dialog.dataset.liveOwned,'true');assert.equal(mounted[0].id,42);
  video.currentTime=37;video.paused=false;
  const expand=dialog.children[0].children[1];click(expand);click(expand);
  assert.equal(mounted.length,1);assert.equal(video.currentTime,37);assert.equal(video.paused,false);
  assert.equal(disposed,0);dialog.close();dialog.close();
  assert.equal(disposed,1);assert.equal(dialog.removed,true);
});


test('a moved preview remains entirely reachable when the viewport shrinks',()=>{
  const f=fixture(),view=f.context.previewWindow('课堂回放');
  view.dialog.style.transform='none';
  view.dialog.getBoundingClientRect=()=>({left:240,top:120,width:366,height:744});
  f.win.innerWidth=390;f.win.innerHeight=844;f.win.dispatchEvent(new Event('resize'));
  assert.equal(view.dialog.style.left,'24px');assert.equal(view.dialog.style.top,'100px');
  view.dialog.close();
});

test('page previews expose selectable text and preserve it when zooming',async()=>{
  const f=fixture(),container=el();
  const text={width:600,height:800,spans:[{text:'Copy this text',bbox:[20,25,110,43],origin:[20,40],size:14,dir:[1,0]}]};
  const pages=f.context.mountDocumentPages(container,{name:'copy.pdf',fetchPage:async()=>response(1),fetchText:async()=>({ok:true,json:async()=>text})});
  await pages.ready;await tick();
  const paper=container.children[0].children[1];
  const layer=paper.children.find(node=>node.classList.contains('course-preview-text-layer'));
  assert.ok(layer,'a raster page needs a selectable text layer');
  assert.equal(layer.children[0].textContent,'Copy this text');
  key(f.doc,'=');assert.ok(layer.style.transform.includes('scale('));
  pages.dispose();
});

test('closing a preview aborts text loading without delaying its first visible page',async()=>{
  const f=fixture(),container=el();let signal,finish;
  const pages=f.context.mountDocumentPages(container,{name:'copy.pdf',fetchPage:async()=>response(1),fetchText:async(_page,requestSignal)=>{signal=requestSignal;await new Promise(resolve=>finish=resolve);return {ok:true,json:async()=>({width:600,height:800,spans:[]})};}});
  await pages.ready;
  assert.ok(container.children[0].children[1].children[0].src);
  pages.dispose();assert.equal(signal.aborted,true);finish();await tick();
  assert.equal(container.children[0].children[1].children.length,1);
});
