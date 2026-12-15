import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const appSource=await readFile(new URL('../app/static/app.js',import.meta.url),'utf8');
const liveSource=await readFile(new URL('../app/static/live.js',import.meta.url),'utf8');
const htmlSource=await readFile(new URL('../app/static/index.html',import.meta.url),'utf8');
const initialRestore=htmlSource.match(/<script>\s*([\s\S]*?)<\/script>/)[1];
const modelSource=await readFile(new URL('../app/static/live-model.mjs',import.meta.url),'utf8');
const bootstrap=appSource.slice(appSource.indexOf('async function enterWorkspace()'),appSource.indexOf('function configureShell()'));

async function fixture({storage=new Map([['live-room-lesson','7']]),status='live',joinFailure=null,connectFailure=null,pauseAt=null}={}){
  class Element{
    constructor(tag,text='',classes=''){Object.assign(this,{tag,textContent:text,className:classes,children:[],dataset:{},hidden:false});const names=new Set();this.classList={add:(...values)=>values.forEach(value=>names.add(value)),remove:(...values)=>values.forEach(value=>names.delete(value)),contains:value=>names.has(value)};}
    append(...nodes){this.children.push(...nodes);if(this===node('liveContent'))renders.push(nodes);}
    replaceChildren(...nodes){this.children=nodes;}
    querySelectorAll(){return [];}
    setAttribute(){}
    removeAttribute(){}
  }
  const nodes=new Map();
  const node=id=>{if(!nodes.has(id))nodes.set(id,new Element('div'));return nodes.get(id);};
  const renders=[];const originalReplace=Element.prototype.replaceChildren;Element.prototype.replaceChildren=function(...children){if(this===node('liveContent'))renders.push(children);originalReplace.call(this,...children);};
  let release;const gate=new Promise(resolve=>{release=resolve;});
  const requests=[],connections=[],disposals=[],notices=[],timers=new Map();
  const lesson={id:7,course_id:2,title:'刷新测试',status,configured:true,materials:[],recordings:[]};
  const user={id:3,username:'alice'};
  const state={token:'current-session',user:null,adminMode:true};
  const location={hash:'#view=live/lesson/7'};
  const context=vm.createContext({window:{addEventListener(){}},AbortController,Date,JSON,URLSearchParams,state,location,
    sessionStorage:{getItem:key=>key==='token'?state.token:storage.get(key)||null,setItem:(key,value)=>storage.set(key,String(value)),removeItem:key=>storage.delete(key)},
    setTimeout:job=>{const id=timers.size+1;timers.set(id,job);return id;},clearTimeout:id=>timers.delete(id),
    document:{getElementById:node,querySelectorAll:()=>[],documentElement:node('html'),body:node('body')},
    $:node,clearInterviewState(){},clearContestState(){},clearTraining(){},clearTrainingAdmin(){},clearCoding(){},clearCodingAdmin(){},
    configureInterviewMode(){},configureAccess(){},views:{live:{}},
    readAppRoute:()=> 'live',
  });
  vm.runInContext(initialRestore,context);
  const modules=(values)=>new vm.SyntheticModule(Object.keys(values),function(){for(const [key,value]of Object.entries(values))this.setExport(key,value);},{context});
  const api=async path=>{requests.push(path);if(path===pauseAt)await gate;if(path==='/me')return user;if(path.endsWith('/join')){const failure=typeof joinFailure==='function'?joinFailure():joinFailure;if(failure)throw failure;return {url:'wss://media.test',token:'fresh-token'};}return lesson;};
  class Classroom{
    constructor(root,value,credentials,onExit){root.replaceChildren(new Element('div','已进入课堂','live-classroom'));this.lesson=value;this.credentials=credentials;this.onExit=onExit;}
    async connect(){connections.push(this.credentials);if(pauseAt==='connect')await gate;if(connectFailure)throw connectFailure;}
    dispose(options){disposals.push(options);}
  }
  const apiModule=modules({api,state,requireAuthenticatedUser:()=>user});
  const ui=modules({el:(...args)=>new Element(...args),button:(text,action,classes)=>Object.assign(new Element('button',text,classes),{action}),
    notify:(...args)=>notices.push(args),confirmAction:async()=>true,modal(){},materialList(){}});
  const course=modules({configureCourseLearning(){},renderCoursePage:async()=>{},clearCourseLearning(){}});
  const model=new vm.SourceTextModule(modelSource,{context});await model.link(()=>{});await model.evaluate();
  const dependencies={api:apiModule,ui,course,model,room:modules({Classroom}),empty:modules({emptyState:()=>new Element('div'),previewWindow(){}}),
    devices:modules({mediaLease(){}}),replay:modules({mountReplayPlayback(){}}),route:modules({writeAppRoute:path=>{location.hash=`#view=${path}`;}})};
  const live=new vm.SourceTextModule(liveSource,{context});
  await live.link(path=>path.includes('replay-player')?dependencies.replay:path.includes('api.js')?dependencies.api:path.includes('live-ui.js')?dependencies.ui:path.includes('live-model')?dependencies.model:
    path.includes('course-learning')?dependencies.course:path.includes('live-room')?dependencies.room:path.includes('live-devices')?dependencies.devices:
      path.includes('view-route')?dependencies.route:dependencies.empty);
  await live.evaluate();
  Object.assign(context,{api,clearLive:live.namespace.clearLive,notify:(...args)=>notices.push(args),
    show:async()=>live.namespace.refreshLive()});
  vm.runInContext(bootstrap,context);
  return {storage,requests,connections,disposals,notices,location,renders,node,release,timers,live:live.namespace,
    start:()=>context.enterWorkspace()};
}

test('refresh restores the classroom after the authenticated workspace initializes',async()=>{
  const f=await fixture();await f.start();
  assert.equal(f.connections.length,1);
  assert.equal(f.connections[0].token,'fresh-token');
  assert.equal(f.storage.get('live-room-lesson'),'7');
  assert.equal(f.live.liveActive(),true);
});

test('repeated refreshes keep readmitting the same classroom with fresh credentials',async()=>{
  const storage=new Map([['live-room-lesson','7']]);
  for(let refresh=0;refresh<3;refresh++){
    const f=await fixture({storage});await f.start();
    assert.equal(f.connections.length,1);
    assert.equal(f.requests.filter(path=>path.endsWith('/join')).length,1);
  }
});

test('an ordinary lesson visit does not automatically join the classroom',async()=>{
  const f=await fixture({storage:new Map()});await f.start();
  assert.equal(f.connections.length,0);
  assert.equal(f.live.liveActive(),false);
});

test('logout or navigation cleanup clears the saved classroom',async()=>{
  const f=await fixture();f.live.clearLive();await f.start();
  assert.equal(f.storage.has('live-room-lesson'),false);
  assert.equal(f.connections.length,0);
});

test('leaving for a course page prevents a later visit from automatically rejoining',async()=>{
  const f=await fixture();await f.start();
  f.location.hash='#view=live/course/2';await f.live.refreshLive();
  assert.equal(f.storage.has('live-room-lesson'),false);
  f.location.hash='#view=live/lesson/7';await f.live.refreshLive();
  assert.equal(f.connections.length,1);
});

test('an ended classroom is never automatically rejoined after refresh',async()=>{
  const f=await fixture({status:'ended'});await f.start();
  assert.equal(f.connections.length,0);
});

test('failed admission reports the restore failure and does not claim an active classroom',async()=>{
  const f=await fixture({joinFailure:new Error('直播媒体服务暂时不可用')});await f.start();
  assert.equal(f.connections.length,0);
  assert.equal(f.live.liveActive(),false);
  assert.ok(f.notices.some(([message])=>message.includes('课堂恢复失败')));
});

for(const pauseAt of ['/live/lessons/7','/live/lessons/7/join','connect']){
  test(`refresh keeps the classroom visible while waiting for ${pauseAt}`,async()=>{
    const f=await fixture({pauseAt});const start=f.start();
    await new Promise(resolve=>setImmediate(resolve));
    try{
      assert.equal(f.node('body').classList.contains('live-immersive'),true);
      assert.ok(f.node('liveContent').children.some(child=>child.className.includes('live-classroom')));
      assert.ok(!f.renders.flat().some(child=>child.className.includes('live-lesson-hero')));
    }finally{f.release();await start;}
    assert.equal(f.timers.size,0);
  });
}

test('failed restore stays in the classroom and offers retry and course navigation',async()=>{
  const f=await fixture({joinFailure:new Error('媒体服务不可用')});await f.start();
  const texts=[];const visit=node=>{texts.push(node.textContent);node.children.forEach(visit);};visit(f.node('liveContent'));
  assert.equal(f.node('body').classList.contains('live-immersive'),true);
  assert.ok(texts.includes('重新连接'));
  assert.ok(texts.includes('返回课程'));
  assert.equal(f.storage.get('live-room-lesson'),'7');
});

test('leaving during admission prevents a late response from remounting the classroom',async()=>{
  const f=await fixture({pauseAt:'/live/lessons/7/join'});const start=f.start();
  await new Promise(resolve=>setImmediate(resolve));
  f.location.hash='#view=live/course/2';await f.live.refreshLive();f.release();await start;
  assert.equal(f.live.liveActive(),false);
  assert.equal(f.node('body').classList.contains('live-immersive'),false);
  assert.equal(f.storage.has('live-room-lesson'),false);
  assert.ok(f.requests.includes('/live/lessons/7/leave'));
});

test('the first paint retains the classroom during login validation',async()=>{
  const f=await fixture({pauseAt:'/me'});const start=f.start();
  try{
    assert.equal(f.node('html').classList.contains('live-restoring'),true);
    assert.equal(f.node('html').classList.contains('session-restoring'),true);
  }finally{f.release();await start;}
  assert.equal(f.node('html').classList.contains('live-restoring'),false);
  assert.equal(f.node('html').classList.contains('session-restoring'),false);
});

test('a normal course visit never displays the initial classroom restore surface',async()=>{
  const f=await fixture({storage:new Map()});
  assert.equal(f.node('html').classList.contains('live-restoring'),false);
});

test('a failed media connection stays in the classroom and releases the failed session',async()=>{
  const f=await fixture({connectFailure:new Error('media connection failed')});await f.start();
  assert.equal(f.node('body').classList.contains('live-immersive'),true);
  assert.equal(f.live.liveActive(),false);
  assert.equal(f.disposals.length,1);
  assert.equal(f.disposals[0].leave,true);
  assert.ok(!f.renders.flat().some(child=>child.className.includes('live-lesson-hero')));
});

test('retry restores the classroom without going through the lesson entrance',async()=>{
  let calls=0;const f=await fixture({joinFailure:()=>calls++===0?new Error('temporary admission failure'):null});await f.start();
  const buttons=[];const visit=node=>{if(node.tag==='button')buttons.push(node);node.children.forEach(visit);};visit(f.node('liveContent'));
  await buttons.find(button=>button.textContent==='重新连接').action();
  assert.equal(f.live.liveActive(),true);
  assert.equal(f.connections.length,1);
  assert.ok(!f.renders.flat().some(child=>child.className.includes('live-lesson-hero')));
});
