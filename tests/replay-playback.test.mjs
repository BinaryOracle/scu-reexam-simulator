import test from 'node:test';
import assert from 'node:assert/strict';
import {attachReplayPlayback} from '../app/static/replay-playback.mjs';

class Video extends EventTarget {
  currentTime=76; paused=false; src=''; loads=0;
  set source(value){this.src=value;this.loads++;}
  play(){this.paused=false;return Promise.resolve();}
  pause(){this.paused=true;}
  removeAttribute(){this.src='';}
  load(){}
}
const ticket=()=>({expires_at:Date.now()/1000+14400,sources:[
  {quality:'smooth',url:'/smooth',label:'流畅'}, {quality:'original',url:'/original',label:'原画'}]});

test('defaults to smooth playback and preserves position and playback when changing quality',async()=>{
  const video=new Video();
  const controller=attachReplayPlayback(video,{loadTicket:async()=>ticket(),initialPosition:76});
  await controller.ready;
  assert.equal(video.src,'/smooth');
  assert.equal(video.preload,'auto');
  video.dispatchEvent(new Event('loadedmetadata'));
  assert.equal(video.currentTime,76);
  video.currentTime=120;
  controller.select('original');
  assert.equal(video.src,'/original');
  video.currentTime=0;
  video.dispatchEvent(new Event('loadedmetadata'));
  assert.equal(video.currentTime,120);
  assert.equal(video.paused,false);
  controller.dispose();
});

test('closing during ticket request never restarts a disposed player',async()=>{
  let resolve;const response=new Promise(done=>{resolve=done;});
  const video=new Video();
  const controller=attachReplayPlayback(video,{loadTicket:()=>response});
  controller.dispose();resolve(ticket());await controller.ready;
  assert.equal(video.src,'');
});

test('buffering is visible and cleared when playback resumes',async()=>{
  const statuses=[];const video=new Video();
  const controller=attachReplayPlayback(video,{loadTicket:async()=>ticket(),onStatus:text=>statuses.push(text)});
  await controller.ready;
  video.dispatchEvent(new Event('waiting'));
  assert.match(statuses.at(-1),/缓冲/);
  video.dispatchEvent(new Event('playing'));
  assert.equal(statuses.at(-1),'');
  controller.dispose();
});

test('a paused replay stays paused when the quality changes',async()=>{
  const video=new Video();video.paused=true;
  const controller=attachReplayPlayback(video,{loadTicket:async()=>ticket()});
  await controller.ready;
  video.dispatchEvent(new Event('loadedmetadata'));
  video.currentTime=88;
  controller.select('original');video.currentTime=0;
  video.dispatchEvent(new Event('loadedmetadata'));
  assert.equal(video.paused,true);
  assert.equal(video.currentTime,88);
  controller.dispose();
});

test('repeated media errors stop after one automatic retry and keep the last position',async()=>{
  const video=new Video();let calls=0;const errors=[];
  const controller=attachReplayPlayback(video,{loadTicket:async()=>{calls++;return ticket();},onError:value=>errors.push(value)});
  await controller.ready;video.dispatchEvent(new Event('loadedmetadata'));
  video.currentTime=120;video.dispatchEvent(new Event('timeupdate'));
  video.error={code:3};video.currentTime=0;video.dispatchEvent(new Event('error'));
  await new Promise(resolve=>setImmediate(resolve));
  video.dispatchEvent(new Event('loadedmetadata'));
  assert.equal(video.currentTime,120);
  video.dispatchEvent(new Event('error'));
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls,2);
  assert.equal(errors.at(-1),true);
  controller.dispose();
});
