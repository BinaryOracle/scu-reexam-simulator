import test from 'node:test';
import assert from 'node:assert/strict';
import { liveRoute, courseCatalogScope, elapsed, recordingText, recordingControl, orderedMembers, mayJoin, needsLessonUpdates } from '../app/static/live-model.mjs';
test('accepts only positive safe course and lesson route identifiers',()=>{
  assert.deepEqual(liveRoute('#view=live/course/12'),{kind:'course',id:12});
  assert.deepEqual(liveRoute('#view=live/lesson/2'),{kind:'lesson',id:2});
  assert.deepEqual(liveRoute('#view=live/plaza'),{kind:'public'});
  assert.deepEqual(liveRoute('#view=live/manage'),{kind:'manage'});
  assert.deepEqual(liveRoute('#view=live/editor/new'),{kind:'editor',id:null,step:'info'});
  assert.deepEqual(liveRoute('#view=live/editor/12/info'),{kind:'editor',id:12,step:'info'});
  assert.deepEqual(liveRoute('#view=live/editor/12/content'),{kind:'editor',id:12,step:'content'});
  assert.deepEqual(liveRoute('#view=live/editor/12/publish'),{kind:'editor',id:12,step:'publish'});
  assert.deepEqual(liveRoute('#view=live/preview/42'),{kind:'preview',id:42});
  assert.deepEqual(liveRoute('#view=live/markdown/12/new'),{kind:'markdown',id:12,assetId:null});
  assert.deepEqual(liveRoute('#view=live/markdown/12/4'),{kind:'markdown',id:12,assetId:4});
  for(const hash of ['#view=live/markdown/0/new','#view=live/markdown/12/0','#view=live/markdown/12/9007199254740992','#view=live/markdown/9007199254740992/new','#view=live/markdown/12/nope'])assert.deepEqual(liveRoute(hash),{kind:'list'});
  for(const hash of ['#view=live/course/0','#view=live/lesson/-1','#view=live/lesson/9007199254740992','#view=live/lesson/2evil','#view=live/editor/0/content','#view=live/editor/9007199254740992/content','#view=live/editor/1/unknown']) assert.deepEqual(liveRoute(hash),{kind:'list'});
});
test('keeps the admin course page focused on management while preserving learner routes in the frontend',()=>{
  assert.equal(courseCatalogScope('list',true),'managed');
  assert.equal(courseCatalogScope('public',true),'managed');
  assert.equal(courseCatalogScope('list',false),'mine');
  assert.equal(courseCatalogScope('public',false),'public');
});
test('formats elapsed classroom time without negative or invalid clocks',()=>{
  assert.equal(elapsed(0),'00:00');assert.equal(elapsed(3661),'01:01:01');assert.equal(elapsed(-1),'00:00');
});
test('keeps host and pending hands prominent without mutating server data',()=>{
  const source=[{user_id:3,username:'B'},{user_id:2,username:'A',hand:true},{user_id:1,username:'Host',is_host:true}];
  assert.deepEqual(orderedMembers(source).map(x=>x.user_id),[1,2,3]);assert.equal(source[0].user_id,3);
});
test('never labels an unfinished or failed recording playable',()=>{
 assert.equal(recordingText('failed'),'录制失败');assert.equal(recordingText('processing'),'回放处理中');assert.equal(recordingText('ready'),'可观看');assert.equal(recordingText('recording'),'正在录制');
});
test('keeps a stalled recording cancellable and prevents repeated stop requests',()=>{
 assert.deepEqual(recordingControl('starting'),{label:'取消录制',disabled:false});
 assert.deepEqual(recordingControl('recording'),{label:'停止录制',disabled:false});
 assert.deepEqual(recordingControl('stopping'),{label:'正在停止',disabled:true});
 assert.deepEqual(recordingControl('processing'),{label:'回放处理中',disabled:true});
});
test('only a live configured classroom accepts entry',()=>{
 assert.equal(mayJoin({status:'scheduled',configured:true}),false);assert.equal(mayJoin({status:'live',configured:false}),false);assert.equal(mayJoin({status:'ended',configured:true}),false);assert.equal(mayJoin({status:'live',configured:true}),true);
});
test('keeps ended lessons fresh until recordings finish',()=>{
  for(const status of ['starting','recording','stopping','processing','unknown']) assert.equal(needsLessonUpdates({status:'ended',recordings:[{status}]}),true);
  assert.equal(needsLessonUpdates({status:'ended',recordings:[{status:'ready'},{status:'failed'}]}),false);
  assert.equal(needsLessonUpdates({status:'ended',recordings:[]}),false);
  assert.equal(needsLessonUpdates({status:'live',recordings:[]}),true);
});

test('replay groups keep playable videos first and hide failed attempts from learners',async()=>{
  const {recordingGroups}=await import('../app/static/live-model.mjs');
  const rows=[{id:1,status:'failed'},{id:2,status:'ready'},{id:3,status:'processing'},{id:4,status:'cancelled'}];
  assert.deepEqual(recordingGroups(rows,false),{ready:[rows[1]],pending:[rows[2]],history:[]});
  assert.deepEqual(recordingGroups(rows,true).history,[rows[0],rows[3]]);
  assert.equal(rows[0].id,1);
});
