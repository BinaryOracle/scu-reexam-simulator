import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

class Element extends EventTarget {
  constructor(tag='div',text='',classes='') {
    super();this.tagName=tag.toUpperCase();this.textContent=text;this.className=classes;
    this.children=[];this.attributes={};this.style={setProperty:()=>{}};this.open=false;this.hidden=false;this.top=0;
    this.classList={add:name=>this.classList.toggle(name,true),remove:name=>this.classList.toggle(name,false),
      contains:name=>this.className.split(' ').includes(name),
      toggle:(name,on)=>{const values=new Set(this.className.split(' ').filter(Boolean));if(on)values.add(name);else values.delete(name);this.className=[...values].join(' ');}};
  }
  append(...nodes){for(const node of nodes){node.parentElement?.children.splice(node.parentElement.children.indexOf(node),1);node.parentElement=this;this.children.push(node);}}
  setAttribute(key,value){this.attributes[key]=String(value);}
  removeAttribute(key){delete this.attributes[key];}
  getBoundingClientRect(){return {top:this.top,bottom:this.top+32,width:this.width||this.parentElement?.getBoundingClientRect().width||960};}
  getClientRects(){return this.hidden?[]:[this.getBoundingClientRect()];}
  scrollIntoView(options){this.scrollOptions=options;}
  focus(){this.focused=true;}
  remove(){this.parentElement.children.splice(this.parentElement.children.indexOf(this),1);}
  querySelectorAll(selector){return this.children.flatMap(node=>[...(selector.split(',').includes(node.tagName.toLowerCase())?[node]:[]),...node.querySelectorAll(selector)]);}
}

function fixture({levels=[1,2,3,2],width=960,captions=[]}={}) {
  const path=new URL('../app/static/course-outline.mjs',import.meta.url);
  assert.ok(readFileSync(new URL('../app/static/course-learning.js',import.meta.url),'utf8').includes('mountMarkdownOutline'));
  const source=readFileSync(path,'utf8').replace(/^import .*;\n/gm,'').replaceAll('export function','function');
  const doc=new EventTarget(),win=new EventTarget();win.matchMedia=()=>({matches:true});win.innerHeight=900;
  const callbacks=new Map();let next=0,resize;
  const el=(...args)=>new Element(...args);
  const context=vm.createContext({el,document:doc,window:win,requestAnimationFrame:fn=>{callbacks.set(++next,fn);return next;},cancelAnimationFrame:id=>callbacks.delete(id),ResizeObserver:class{constructor(fn){resize=fn;}observe(){}disconnect(){this.disconnected=true;}}});
  const content=el(),reading=el(),markdown=el();reading.width=width;reading.append(markdown);content.append(reading);
  const headings=levels.map((level,index)=>{const heading=el(`h${level}`,captions[index]??(index===2?'重复标题':'标题'));heading.top=100+index*300;markdown.append(heading);return heading;});
  vm.runInContext(source,context);
  const dispose=context.mountMarkdownOutline(reading,markdown,content);
  const all=node=>[node,...node.children.flatMap(all)];const find=cls=>all(reading).find(node=>node.classList.contains(cls));
  const flush=()=>{const pending=[...callbacks.values()];callbacks.clear();pending.forEach(fn=>fn());};
  return {content,reading,markdown,headings,dispose,doc,win,find,resize:()=>resize?.(),flush,items:()=>all(reading).filter(node=>node.classList.contains('course-reading-toc-item')),links:()=>all(reading).filter(node=>node.classList.contains('course-reading-toc-link'))};
}

test('indexes all heading levels with unique targets, excluding empty headings',()=>{
  const f=fixture({levels:[1,2,4,6,2,3],captions:['标题','标题','重复标题','四级内容','标题','  ']});
  assert.equal(f.links().length,5);
  assert.equal(new Set(f.headings.slice(0,5).map(heading=>heading.id)).size,5);
  assert.equal(f.links()[2].attributes['aria-controls'],f.headings[2].id);
  assert.equal(f.find('course-reading-toc').open,true);f.dispose();
});

test('lets readers collapse and expand a heading section without disabling its anchor',()=>{
  const f=fixture({levels:[1,2,3,2,1]});
  const items=f.items();
  assert.equal(items[1].children[1].children.length,1);
  const toggle=items[1].children[0].children[0];
  const children=items[1].children[1];
  assert.equal(children.hidden,false);
  toggle.dispatchEvent(new Event('click'));
  assert.equal(children.hidden,true);
  assert.equal(toggle.attributes['aria-expanded'],'false');
  f.links()[0].dispatchEvent(new Event('click'));
  assert.equal(f.headings[0].scrollOptions.block,'start');
  toggle.dispatchEvent(new Event('click'));
  assert.equal(children.hidden,false);
  assert.equal(toggle.attributes['aria-expanded'],'true');
  f.dispose();
});

test('reopens a collapsed ancestor when scrolling to one of its child headings',()=>{
  const f=fixture({levels:[1,2,3]});
  const parent=f.items()[1],children=parent.children[1];
  children.hidden=true;parent.children[0].children[0].textContent='+';
  f.headings[2].top=50;f.doc.dispatchEvent(new Event('scroll'));f.flush();
  assert.equal(children.hidden,false);
  assert.equal(parent.children[0].children[0].attributes['aria-expanded'],'true');
  f.dispose();
});

test('scrolls to a heading and highlights it without rewriting the application route',()=>{
  const f=fixture();const target=f.headings[2];
  f.links()[2].dispatchEvent(new Event('click',{cancelable:true}));
  assert.equal(target.scrollOptions.block,'start');
  assert.equal(target.scrollOptions.behavior,'auto');
  assert.equal(f.links()[2].attributes['aria-current'],'location');f.dispose();
});

test('tracks upwards and downwards scrolling, also inside fullscreen content',()=>{
  const f=fixture();f.flush();
  f.headings.forEach((heading,index)=>{heading.top=-550+index*300;});
  f.doc.dispatchEvent(new Event('scroll'));f.flush();assert.equal(f.links()[2].attributes['aria-current'],'location');
  f.headings.forEach((heading,index)=>{heading.top=20+index*300;});
  f.doc.dispatchEvent(new Event('scroll'));f.flush();assert.equal(f.links()[0].attributes['aria-current'],'location');
  f.content.classList.add('is-reader-fullscreen');f.content.top=30;
  f.headings.forEach((heading,index)=>{heading.top=-500+index*300;});
  f.doc.dispatchEvent(new Event('scroll'));f.flush();assert.equal(f.links()[2].attributes['aria-current'],'location');f.dispose();
});

test('uses a closed compact outline on narrow cards and respects manual toggling on resize',()=>{
  const f=fixture({width:500});assert.equal(f.find('course-reading-toc').open,false);
  f.reading.width=1000;f.resize();assert.equal(f.find('course-reading-toc').open,true);
  const toc=f.find('course-reading-toc');toc.open=false;toc.dispatchEvent(new Event('toggle'));
  f.reading.width=960;f.resize();assert.equal(toc.open,false);f.dispose();
});

test('keeps the selected heading highlighted after fractional pixel scroll positioning',()=>{
  const f=fixture();f.headings.forEach((heading,index)=>{heading.top=-499.5+index*300;});
  f.doc.dispatchEvent(new Event('scroll'));f.flush();
  assert.equal(f.links()[2].attributes['aria-current'],'location');f.dispose();
});

test('does not close a manually opened compact outline when opening resizes the card',()=>{
  const f=fixture({width:500});const toc=f.find('course-reading-toc');
  f.find('course-reading-toc-summary').dispatchEvent(new Event('click'));
  toc.open=true;f.resize();toc.dispatchEvent(new Event('toggle'));
  assert.equal(toc.open,true);f.dispose();
});

test('does not create an outline for an unstructured article and removes listeners on disposal',()=>{
  const small=fixture({levels:[1]});assert.equal(small.find('course-reading-toc'),undefined);small.dispose();
  const f=fixture();f.dispose();f.headings[2].top=-300;f.doc.dispatchEvent(new Event('scroll'));f.flush();
  assert.equal(f.links()[2]?.attributes['aria-current'],undefined);
});
