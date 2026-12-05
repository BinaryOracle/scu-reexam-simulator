import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source=readFileSync(new URL('../app/static/preview-gestures-core.js',import.meta.url),'utf8').replaceAll('export function','function');
function fixture(){
  const document=new EventTarget(),viewport=new EventTarget(),outside={};
  Object.assign(viewport,{style:{},clientHeight:600,contains:node=>node===viewport,setAttribute(){}});
  const context=vm.createContext({document,Math});vm.runInContext(source,context);Object.assign(context,context.scuPreviewGestures);
  let zoom=1;const anchors=[];
  const dispose=context.bindPreviewGestures(viewport,{getZoom:()=>zoom,onZoom:(value,anchor)=>{zoom=value;anchors.push(anchor);}});
  const send=(target,type,fields={})=>{const event=new Event(type,{cancelable:true});Object.assign(event,fields);target.dispatchEvent(event);return event;};
  return {viewport,document,outside,dispose,send,anchors,get zoom(){return zoom;}};
}
test('ordinary wheel scrolling stays native, while trackpad pinch and Ctrl-wheel zoom at the pointer',()=>{
  const f=fixture();assert.equal(f.send(f.viewport,'wheel',{deltaY:80}).defaultPrevented,false);assert.equal(f.zoom,1);
  assert.equal(f.send(f.viewport,'wheel',{ctrlKey:true,deltaY:-40,clientX:240,clientY:180}).defaultPrevented,true);
  assert.ok(f.zoom>1);assert.deepEqual(JSON.parse(JSON.stringify(f.anchors[0])),{x:240,y:180});
  for(let i=0;i<60;i++)f.send(f.viewport,'wheel',{ctrlKey:true,deltaY:-200});
  assert.equal(f.zoom,3);f.dispose();
});
test('Cmd/Ctrl shortcuts zoom only the active preview and leave text editing untouched',()=>{
  const f=fixture();
  assert.equal(f.send(f.document,'keydown',{key:'=',metaKey:true}).defaultPrevented,true);assert.ok(f.zoom>1);
  f.send(f.document,'keydown',{key:'-',ctrlKey:true});assert.ok(Math.abs(f.zoom-1)<.00001);
  f.send(f.document,'keydown',{key:'0',metaKey:true});assert.equal(f.zoom,1);
  f.document.closest=()=>({tagName:'TEXTAREA'});
  assert.equal(f.send(f.document,'keydown',{key:'=',metaKey:true}).defaultPrevented,false);
  delete f.document.closest;
  // Outside interaction returns shortcuts to the browser and page.
  f.send(f.document,'pointerdown');
  assert.equal(f.send(f.document,'keydown',{key:'=',metaKey:true}).defaultPrevented,false);
  f.send(f.viewport,'pointerenter');assert.equal(f.send(f.document,'keydown',{key:'=',ctrlKey:true}).defaultPrevented,true);
  f.dispose();assert.equal(f.send(f.document,'keydown',{key:'=',metaKey:true}).defaultPrevented,false);
});
test('Safari trackpad and touchscreen pinch use the gesture baseline instead of compounding every move',()=>{
  const f=fixture();
  assert.equal(f.send(f.viewport,'gesturestart',{scale:1}).defaultPrevented,true);
  f.send(f.viewport,'gesturechange',{scale:1.5,clientX:100,clientY:80});assert.equal(f.zoom,1.5);
  f.send(f.viewport,'gesturechange',{scale:2});assert.equal(f.zoom,2);
  f.send(f.viewport,'gestureend');
  f.send(f.viewport,'touchstart',{touches:[{clientX:0,clientY:0},{clientX:100,clientY:0}]});
  assert.equal(f.send(f.viewport,'touchmove',{touches:[{clientX:0,clientY:0},{clientX:50,clientY:0}]}).defaultPrevented,true);
  assert.equal(f.zoom,1);f.dispose();
});
test('two open previews do not both consume a keyboard shortcut',()=>{
  const document=new EventTarget(),context=vm.createContext({document,Math});vm.runInContext(source,context);Object.assign(context,context.scuPreviewGestures);
  const make=()=>{const v=new EventTarget();v.setAttribute=()=>{};v.contains=n=>n===v;v.style={};return v;};
  let a=1,b=1;const first=make(),second=make();
  const da=context.bindPreviewGestures(first,{getZoom:()=>a,onZoom:value=>a=value});
  const db=context.bindPreviewGestures(second,{getZoom:()=>b,onZoom:value=>b=value});
  const key=new Event('keydown',{cancelable:true});Object.assign(key,{key:'=',ctrlKey:true});document.dispatchEvent(key);
  assert.equal(a,1);assert.ok(b>1);da();db();
});

test('zoom preserves the content point under the pointer rather than jumping back to the top',()=>{
  const context=vm.createContext({Math});vm.runInContext(source,context);Object.assign(context,context.scuPreviewGestures);
  const viewport={clientWidth:400,clientHeight:300,scrollLeft:80,scrollTop:120,getBoundingClientRect:()=>({left:0,top:0})};
  let width=600,height=800;
  const paper={getBoundingClientRect:()=>({left:-viewport.scrollLeft,top:-viewport.scrollTop,width,height})};
  const x=150,y=90,rx=(x+viewport.scrollLeft)/width,ry=(y+viewport.scrollTop)/height;
  context.preservePreviewAnchor(viewport,paper,()=>{width*=1.5;height*=1.5;},{x,y});
  assert.equal(-viewport.scrollLeft+rx*width,x);assert.equal(-viewport.scrollTop+ry*height,y);
});

test('handled pinch stays out of the embedded table scroll handlers while ordinary scrolling is untouched',()=>{
 const f=fixture();
 const ordinary=f.send(f.viewport,'wheel',{deltaY:40});
 assert.equal(ordinary.defaultPrevented,false);assert.equal(ordinary.cancelBubble,false);
 const pinch=f.send(f.viewport,'wheel',{ctrlKey:true,deltaY:-40});
 assert.equal(pinch.defaultPrevented,true);assert.equal(pinch.cancelBubble,true);assert.ok(f.zoom>1);
 f.dispose();
 const after=f.send(f.viewport,'wheel',{ctrlKey:true,deltaY:-40});assert.equal(after.defaultPrevented,false);assert.equal(after.cancelBubble,false);
});
