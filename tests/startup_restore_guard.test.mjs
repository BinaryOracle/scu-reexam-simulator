import assert from 'node:assert/strict';
import test from 'node:test';
import vm from 'node:vm';
import {readFile} from 'node:fs/promises';

const html=await readFile(new URL('../app/static/index.html',import.meta.url),'utf8');
const startupScript=html.match(/<script>\s*([\s\S]*?)<\/script>/)[1];

function fixture({token='session-token'}={}){
  const classes=new Set();
  const nodes={login:{hidden:false},app:{hidden:true},notification:{hidden:true,textContent:''}};
  let timer;let onError;
  const document={documentElement:{classList:{add:(value)=>classes.add(value),remove:(...values)=>values.forEach(value=>classes.delete(value)),contains:value=>classes.has(value)}},getElementById:id=>nodes[id]};
  const context=vm.createContext({document,location:{hash:''},window:{addEventListener:(type,callback)=>{if(type==='error')onError=callback;}},sessionStorage:{getItem:key=>key==='token'?token:null,removeItem(){}},setTimeout:callback=>(timer=callback),clearTimeout:()=>{timer=null}});
  vm.runInContext(startupScript,context);
  return {classes,nodes,fire:()=>timer?.(),failModule:()=>onError?.({target:{tagName:'SCRIPT',type:'module'}})};
}

test('a module loading error immediately releases the restore overlay',()=>{
  const page=fixture();
  page.failModule();
  assert.equal(page.classes.has('session-restoring'),false);
  assert.equal(page.nodes.login.hidden,false);
  assert.match(page.nodes.notification.textContent,/刷新页面/);
});

test('a failed app module load releases the restore overlay and exposes login',()=>{
  const page=fixture();
  assert.equal(page.classes.has('session-restoring'),true);
  page.fire();
  assert.equal(page.classes.has('session-restoring'),false);
  assert.equal(page.nodes.login.hidden,false);
  assert.equal(page.nodes.app.hidden,true);
  assert.match(page.nodes.notification.textContent,/刷新页面/);
});

test('the restore fallback does not interfere when no saved session exists',()=>{
  const page=fixture({token:null});
  assert.equal(page.classes.has('session-restoring'),false);
  page.fire();
  assert.equal(page.nodes.notification.hidden,true);
});
