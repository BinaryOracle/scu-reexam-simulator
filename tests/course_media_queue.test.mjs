import assert from 'node:assert/strict';
import test from 'node:test';
import {runBoundedCourseLoads,mountDeferredCourseMedia,mountLazyCourseImages} from '../app/static/course-media-queue.mjs';

test('loads many course assets concurrently without exceeding the worker limit',async()=>{
  let active=0,peak=0,completed=0;
  await runBoundedCourseLoads(Array.from({length:12},()=>async()=>{
    active++;peak=Math.max(peak,active);
    await new Promise(resolve=>setTimeout(resolve,2));
    active--;completed++;
  }),3);
  assert.equal(completed,12);
  assert.equal(peak,3);
});

test('keeps processing queued course assets after an individual load fails',async()=>{
  const completed=[];
  await runBoundedCourseLoads([
    async()=>{throw new Error('temporary fetch failure');},
    async()=>{completed.push('second');},
    async()=>{completed.push('third');}
  ],1);
  assert.deepEqual(completed,['second','third']);
});

test('does not request media until clicked and releases a late result after leaving the lesson',async()=>{
  const activate=new EventTarget();activate.setAttribute=()=>{};const player={hidden:true},status={};
  let started=0,released=0,resolve;
  const dispose=mountDeferredCourseMedia(player,activate,status,()=>{started++;return new Promise(done=>resolve=done);});
  assert.equal(started,0);
  activate.dispatchEvent(new Event('click'));activate.dispatchEvent(new Event('click'));
  assert.equal(started,1);
  dispose();resolve(()=>{released++;});await new Promise(done=>setImmediate(done));
  assert.equal(released,1);assert.equal(player.hidden,true);
});

test('permits retry after media authorization fails',async()=>{
  const activate=new EventTarget();activate.setAttribute=()=>{};const player={hidden:true},status={};let tries=0;
  const dispose=mountDeferredCourseMedia(player,activate,status,async()=>{
    if(++tries===1)throw new Error('链接暂时不可用');return ()=>{};
  });
  activate.dispatchEvent(new Event('click'));await new Promise(done=>setImmediate(done));
  assert.equal(activate.disabled,false);assert.match(status.textContent,/链接暂时不可用/);
  activate.dispatchEvent(new Event('click'));await new Promise(done=>setImmediate(done));
  assert.equal(player.hidden,false);assert.equal(activate.hidden,true);dispose();
});

test('stops taking queued document requests when the lesson changes',async()=>{
  let current=true,count=0;
  await runBoundedCourseLoads(Array.from({length:30},()=>async()=>{count++;current=false;}),1,()=>current);
  assert.equal(count,1);
});

test('fetches authenticated document images only near the viewport and cancels pending images on exit',async()=>{
  const original=globalThis.IntersectionObserver;let callback,disconnected=false;
  globalThis.IntersectionObserver=class{
    constructor(fn){callback=fn;}observe(){}unobserve(){}disconnect(){disconnected=true;}
  };
  try{
    const images=Array.from({length:50},()=>({}));let calls=0;
    const dispose=mountLazyCourseImages(images,async()=>{calls++;});
    assert.equal(calls,0);
    callback([{target:images[0],isIntersecting:true}]);
    await new Promise(done=>setImmediate(done));assert.equal(calls,1);
    dispose();callback([{target:images[1],isIntersecting:true}]);
    await new Promise(done=>setImmediate(done));assert.equal(calls,1);assert.equal(disconnected,true);
  }finally{globalThis.IntersectionObserver=original;}
});
