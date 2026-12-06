import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const read=path=>readFileSync(new URL(path,import.meta.url),'utf8');
const source=read('../app/static/course-learning.js').replace(/^import .*;\n/gm,'').replaceAll('export function','function').replaceAll('export async function','async function');

class Node extends EventTarget{
  constructor(tag,text='',classes=''){super();this.tag=tag;this.textContent=text;this.className=classes;this.children=[];this.hidden=false;this.value='';}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this.children=nodes;}
  querySelectorAll(){return [];}
  setAttribute(){}
  focus(){}
}

function editor(course=null){
  const root=new Node('div'),requests=[];
  const el=(...args)=>new Node(...args);
  const input=(value='',type='text')=>Object.assign(el('input'),{value,type});
  const field=(label,control)=>{const node=el('label',label);node.append(control);return node;};
  const button=(label,action,classes)=>Object.assign(el('button',label,classes),{action});
  const context=vm.createContext({el,input,field,button,Event,closeCourseMenusOutsideClick:()=>{},document:{getElementById:()=>root,addEventListener:()=>{}},state:{user:{id:1}},
    api:async(path,options)=>{requests.push({path,...JSON.parse(options.body)});return {id:7};},notify:()=>{}});
  vm.runInContext(source,context);
  vm.runInContext(`
    pageTitle=()=>el('header');
    markdownEditor=(_label,value)=>({editor:input(value),container:el('div'),bindSave:()=>{}});
    editorCoverField=()=>({area:el('div'),preset:'current'});
    editorStepNavigation=()=>el('nav');
    goTo=()=>{};
  `,context);
  context.renderEditorInfo(course?.id,course,root);
  const nodes=node=>[node,...node.children.flatMap(nodes)];
  const all=nodes(root),access=all.find(node=>node.tag==='select'),numbers=all.filter(node=>node.type==='number'),dates=all.filter(node=>node.type==='date'),price=numbers[0],start=dates[0],end=dates[1];
  return {requests,access,price,priceField:all.find(node=>node.children.includes(price)),
    start,end,dateField:all.find(node=>node.children.includes(start)),
    title:all.find(node=>node.tag==='input'&&node.type==='text'),save:all.find(node=>node.textContent===(course?'保存课程信息':'保存草稿并继续'))};
}

test('switching a new course to points exposes price and date-range fields',async()=>{
  const f=editor();
  assert.deepEqual(f.access.children.map(option=>option.value),['public','roster','points']);
  assert.equal(f.priceField.hidden,true);
  f.access.value='points';f.access.dispatchEvent(new Event('change'));
  assert.equal(f.priceField.hidden,false);
  assert.equal(f.price.hidden,false);
  assert.equal(f.dateField.hidden,false);
  f.title.value='付费课程';f.price.value='25';f.start.value='2026-12-01';f.end.value='2027-12-01';await f.save.action();
  assert.equal(f.requests[0].access_mode,'points');assert.equal(f.requests[0].points_price,25);
  assert.equal(f.requests[0].points_access_start_date,'2026-12-01');assert.equal(f.requests[0].points_access_end_date,'2027-12-01');
  f.access.value='roster';f.access.dispatchEvent(new Event('change'));
  assert.equal(f.priceField.hidden,true);
});

test('editing a paid course retains its configured date range',async()=>{
  const f=editor({id:7,title:'付费课程',access_mode:'points',points_price:25,points_access_start_date:'2026-12-01',points_access_end_date:'2027-12-01'});
  assert.equal(f.access.value,'points');assert.equal(f.price.hidden,false);assert.equal(f.priceField.hidden,false);
  assert.equal(f.price.value,'25');assert.equal(f.start.value,'2026-12-01');assert.equal(f.end.value,'2027-12-01');await f.save.action();
  assert.equal(f.requests[0].points_price,25);assert.equal(f.requests[0].points_access_start_date,'2026-12-01');
  assert.equal(f.requests[0].points_access_end_date,'2027-12-01');
});

test('administrator publish view explains course participation and purchase duration',()=>{
  assert.match(source,/enrollment_summary/);
  assert.match(source,/points_access_start_date/);
  assert.match(source,/points_access_end_date/);
  assert.match(source,/已购买/);
  assert.match(source,/已加入学习/);
});

test('the document and parent imports refresh cached course access forms',()=>{
  const version='20261206-admin-access-v1';
  assert.match(read('../app/static/index.html'),/app\.js\?v=20261206-admin-access-v1/);
  assert.ok(read('../app/static/app.js').includes(`live.js?v=${version}`));
  assert.ok(read('../app/static/live.js').includes(`course-learning.js?v=${version}`));
  assert.ok(read('../app/static/course-learning.js').includes('course-outline.mjs?v=20261205-outline-folding-v1'));
  assert.match(read('../app/static/course-learning.js'),/course-media-queue\.mjs\?v=[^'\"]+/);
  assert.match(read('../app/static/index.html'), /course-learning\.css\?v=[^"\s]+/);
});

test('uses the lightweight permission-filtered outline in the reader',()=>{
  const study=source.slice(source.indexOf('async function renderStudy('));
  assert.match(study,/api\(`\/courses\/\$\{lesson\.course_id\}\/outline`,\{signal:resources.signal\}\)/);
  assert.doesNotMatch(study,/const coursePath=/);
});
