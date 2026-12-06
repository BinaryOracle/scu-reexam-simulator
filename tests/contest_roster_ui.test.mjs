import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../app/static/contest-roster.js", import.meta.url), "utf8");
const styles = await readFile(new URL("../app/static/style.css", import.meta.url), "utf8");

test("participant picker uses a structured compact selection panel", () => {
  assert.match(source, /contest-roster-count/);
  assert.match(source, /contest-roster-search/);
  assert.match(source, /contest-roster-actions/);
  assert.match(source, /contest-roster-user-identity/);
  assert.match(source, /contest-roster-user-copy/);
  assert.match(source, /contest-roster-user-avatar/);
  assert.match(source, /toggleFilteredRosterSelection\(selected, filtered\(\), packageParticipantIds\)/);
  assert.doesNotMatch(source, /清空选择/);
  assert.match(styles, /\.contest-roster-tools\s*\{[^}]*display:\s*grid/s);
  assert.match(styles, /\.contest-roster-list\s*\{[^}]*max-height:/s);
  assert.match(styles, /\.contest-roster-user\[data-selected="true"\]/);
  assert.match(styles, /@media\s*\(max-width:\s*620px\)[\s\S]*?\.contest-roster-actions/);
});

test('contest-only roster creation uses narrow package options and editing reuses roster options',async()=>{
 const vm=await import('node:vm');const start=source.indexOf('export async function loadContestRoster');const end=source.indexOf('export function resetContestRoster',start);
 const calls=[];const context=vm.createContext({turn:0,owner:null,loaded:false,selected:new Set(),selectedPackages:new Set(),packages:[],users:[],query:'',legacy:false,state:{token:'token'},render(){},
 api:async path=>{calls.push(path);if(path==='/admin/service-packages')throw new Error('forbidden');if(path.endsWith('/participants'))return {participant_ids:[3],package_ids:[9],available_packages:[{id:9,name:'套餐',enabled:true}]};return [];} });
 vm.runInContext(source.slice(start,end).replace('export ',''),context);
 assert.equal(await context.loadContestRoster(),true);assert.ok(calls.includes('/admin/contest-package-options'));assert.ok(!calls.includes('/admin/service-packages'));
 calls.length=0;assert.equal(await context.loadContestRoster(2),true);assert.deepEqual(calls,['/admin/contest-participants','/admin/contests/2/participants']);assert.equal(context.packages[0].id,9);
});
