import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const appSource=await readFile(new URL('../app/static/app.js',import.meta.url),'utf8');
const liveSource=await readFile(new URL('../app/static/live.js',import.meta.url),'utf8');
const modelSource=await readFile(new URL('../app/static/live-model.mjs',import.meta.url),'utf8');
const bootstrap=appSource.slice(appSource.indexOf('async function enterWorkspace()'),appSource.indexOf('function configureShell()'));

async function fixture({storage=new Map([['live-room-lesson','7']]),status='live',joinFailure=null}={}){
  class Element{
    constructor(tag,text='',classes=''){Object.assign(this,{tag,textContent:text,className:classes,children:[],dataset:{},hidden:false});this.classList={add(){},remove(){}};}
    append(...nodes){this.children.push(...nodes);}
    replaceChildren(...nodes){this.children=nodes;}
    querySelectorAll(){return [];}
    setAttribute(){}
    removeAttribute(){}
  }
  const nodes=new Map();
  const node=id=>{if(!nodes.has(id))nodes.set(id,new Element('div'));return nodes.get(id);};
  const requests=[],connections=[],disposals=[],notices=[],timers=new Map();
  const lesson={id:7,course_id:2,title:'刷新测试',status,configured:true,materials:[],recordings:[]};
  const user={id:3,username:'alice'};
  const state={token:'current-session',user:null,adminMode:true};
  const location={hash:'#view=live/lesson/7'};
  const context=vm.createContext({AbortController,Date,JSON,URLSearchParams,state,location,
    sessionStorage:{getItem:key=>storage.get(key)||null,setItem:(key,value)=>storage.set(key,String(value)),removeItem:key=>storage.delete(key)},
    setTimeout:job=>{const id=timers.size+1;timers.set(id,job);return id;},clearTimeout:id=>timers.delete(id),
    document:{getElementById:node,querySelectorAll:()=>[],documentElement:node('html'),body:node('body')},
    $:node,clearInterviewState(){},clearContestState(){},clearTraining(){},clearTrainingAdmin(){},clearCoding(){},clearCodingAdmin(){},
    configureInterviewMode(){},configureAccess(){},views:{live:{}},
    readAppRoute:()=> 'live',
  });
  const modules=(values)=>new vm.SyntheticModule(Object.keys(values),function(){for(const [key,value]of Object.entries(values))this.setExport(key,value);},{context});
  const api=async path=>{requests.push(path);if(path==='/me')return user;if(path.endsWith('/join')){if(joinFailure)throw joinFailure;return {url:'wss://media.test',token:'fresh-token'};}return lesson;};
  class Classroom{
    constructor(root,value,credentials,onExit){this.lesson=value;this.credentials=credentials;this.onExit=onExit;}
    async connect(){connections.push(this.credentials);}
    dispose(options){disposals.push(options);}
  }
  const apiModule=modules({api,state,requireAuthenticatedUser:()=>user});
  const ui=modules({el:(...args)=>new Element(...args),button:(text,action,classes)=>Object.assign(new Element('button',text,classes),{action}),
    notify:(...args)=>notices.push(args),confirmAction:async()=>true,modal(){},materialList(){}});
  const course=modules({configureCourseLearning(){},renderCoursePage:async()=>{},clearCourseLearning(){}});
  const model=new vm.SourceTextModule(modelSource,{context});await model.link(()=>{});await model.evaluate();
  const dependencies={api:apiModule,ui,course,model,room:modules({Classroom}),empty:modules({emptyState:()=>new Element('div')}),
    devices:modules({mediaLease(){}}),route:modules({writeAppRoute:path=>{location.hash=`#view=${path}`;}})};
  const live=new vm.SourceTextModule(liveSource,{context});
  await live.link(path=>path.includes('api.js')?dependencies.api:path.includes('live-ui.js')?dependencies.ui:path.includes('live-model')?dependencies.model:
    path.includes('course-learning')?dependencies.course:path.includes('live-room')?dependencies.room:path.includes('live-devices')?dependencies.devices:
      path.includes('view-route')?dependencies.route:dependencies.empty);
  await live.evaluate();
  Object.assign(context,{api,clearLive:live.namespace.clearLive,notify:(...args)=>notices.push(args),
    show:async()=>live.namespace.refreshLive()});
  vm.runInContext(bootstrap,context);
  return {storage,requests,connections,disposals,notices,location,live:live.namespace,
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
