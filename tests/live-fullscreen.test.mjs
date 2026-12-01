import test from 'node:test';
import assert from 'node:assert/strict';
import {createFullscreenControl} from '../app/static/live-fullscreen.mjs';

function fixture({reject=false}={}){
  const listeners=new Map(),messages=[];let requests=0,exits=0;
  const document={fullscreenElement:null,addEventListener:(name,fn)=>listeners.set(name,fn),removeEventListener:(name,fn)=>{if(listeners.get(name)===fn)listeners.delete(name);},
    async exitFullscreen(){exits++;this.fullscreenElement=null;listeners.get('fullscreenchange')?.();}};
  const shell={async requestFullscreen(){requests++;if(reject)throw new Error('denied');document.fullscreenElement=shell;listeners.get('fullscreenchange')?.();}};
  const makeButton=(_label,action,className)=>({action,className,attributes:{},setAttribute(name,value){this.attributes[name]=value;}});
  const control=createFullscreenControl(shell,{document,button:makeButton,notify:message=>messages.push(message)});
  return {control,document,shell,messages,requests:()=>requests,exits:()=>exits,listeners};
}

test('fullscreen control changes its icon and accessible label with browser fullscreen state',async()=>{
  const f=fixture(),node=f.control.node;
  assert.equal(node.attributes['aria-label'],'进入全屏');
  assert.equal(node.attributes['aria-pressed'],'false');
  assert.match(node.innerHTML,/M8 3H3v5/);
  await node.action();
  assert.equal(f.requests(),1);
  assert.equal(node.attributes['aria-label'],'退出全屏');
  assert.equal(node.attributes['aria-pressed'],'true');
  assert.match(node.innerHTML,/M3 8h5V3/);
  await node.action();
  assert.equal(f.exits(),1);
  assert.equal(node.attributes['aria-label'],'进入全屏');
});

test('fullscreen control reports a rejected browser request and removes its listener',async()=>{
  const f=fixture({reject:true});
  await f.control.node.action();
  assert.equal(f.messages.length,1);
  assert.match(f.messages[0],/浏览器.*全屏/);
  f.control.dispose();
  assert.equal(f.listeners.has('fullscreenchange'),false);
});
