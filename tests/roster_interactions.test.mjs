import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import {filterRosterUsers, toggleFilteredRosterSelection} from '../app/static/roster-selection.mjs';

class Element {
  constructor(tag, text = '', className = '') {
    Object.assign(this, {tag, textContent: text, className, value: '', children: [], dataset: {}, listeners: {}});
  }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  addEventListener(type, handler) { this.listeners[type] = handler; }
  setAttribute(name, value) { this[name] = value; }
  querySelector() { return null; }
  get childElementCount() { return this.children.length; }
}
const el = (...args) => new Element(...args);
function button(text, handler, className) {
  const node = el('button', text, className);
  node.addEventListener('click', handler);
  return node;
}
function find(root, predicate) {
  return [root, ...root.children.flatMap(child => find(child, predicate))].filter(predicate);
}
const byClass = (root, name) => find(root, node => node.className.split(' ').includes(name));
const people = [
  {id: 1, username: 'package-only', package_ids: [4], is_active: true},
  {id: 2, username: 'manual-and-package', package_ids: [4], is_active: true},
  {id: 3, username: 'manual-only', package_ids: [], is_active: true},
  {id: 5, username: 'unselected', package_ids: [], is_active: true},
];

async function fixture(kind) {
  const root = el('div');
  const saved = [];
  const context = vm.createContext({el, button, filterRosterUsers, toggleFilteredRosterSelection,
    state: {token: 'session', user: {id: 99}}, $: () => root,
    api: async (path, options) => {
      if (options) { saved.push(JSON.parse(options.body)); return {}; }
      if (path === '/admin/contest-participants' || path === '/live/people') return people;
      if (path === '/admin/service-packages') return [{id: 4, name: '套餐', enabled: true}];
      return {participant_ids: [2, 3], package_ids: [4], available_packages: [{id: 4, name: '套餐', enabled: true}]};
    },
    allLessons: () => [], accessDateRange: () => '', deleteCourseAction: () => el('button'),
    notify: () => {}, renderCoursePage: async () => {}, json: JSON.stringify,
  });
  if (kind === 'contest') {
    const source = readFileSync(new URL('../app/static/contest-roster.js', import.meta.url), 'utf8')
      .replace(/^import .*;\n/gm, '').replace(/^export /gm, '');
    vm.runInContext(source, context);
    await vm.runInContext('loadContestRoster(9)', context);
  } else {
    const source = readFileSync(new URL('../app/static/course-learning.js', import.meta.url), 'utf8');
    const start = source.indexOf('async function renderEditorPublish(');
    vm.runInContext('let generation=0;\n' + source.slice(start, source.indexOf('\nasync function renderCourse(', start)), context);
    context.target = root;
    context.course = {id: 9, title: '课程', access_mode: 'roster', publication_status: 'published',
      host_id: 99, member_ids: [2, 3], package_member_ids: [1, 2],
      enrollment_summary: {students: [{id: 1, source: '套餐授权'}, {id: 2, source: '手动分配'}]}};
    await vm.runInContext('renderEditorPublish(course,0,target)', context);
  }
  return {root, async ids() {
    if (kind === 'contest') return Array.from(vm.runInContext('contestParticipantIds()', context));
    await find(root, node => node.textContent === '保存发布设置')[0].listeners.click();
    return saved.at(-1).member_ids;
  }};
}

for (const kind of ['course', 'contest']) {
  test(`${kind}: automatic users are checked and locked; batch selection preserves grant sources`, async () => {
    const {root, ids} = await fixture(kind);
    const rowClass = kind === 'course' ? 'course-roster-person' : 'contest-roster-user';
    const rows = () => byClass(root, rowClass);
    const checks = () => rows().map(row => row.children[0]);
    assert.deepEqual(checks().map(check => Boolean(check.checked)), [true, true, true, false]);
    assert.deepEqual(checks().map(check => Boolean(check.disabled)), [true, true, false, false]);
    for (const [index, row] of rows().entries()) {
      assert.equal(row.children.length, index < 2 ? 3 : 2);
      if (index < 2) assert.equal(row.children[2].textContent, '套餐自动授权');
    }
    assert.deepEqual(await ids(), [2, 3]);
    await find(root, node => node.textContent === '选择筛选结果')[0].listeners.click();
    assert.deepEqual(await ids(), [2, 3, 5]);
    await find(root, node => node.textContent === '取消选择筛选结果')[0].listeners.click();
    assert.deepEqual(await ids(), [2]);
    assert.deepEqual(checks().map(check => Boolean(check.checked)), [true, true, false, false]);
    const search = find(root, node => node.type === 'search')[0];
    search.value = 'package'; search.listeners.input();
    const batch = find(root, node => node.textContent === '选择筛选结果')[0];
    assert.equal(batch.disabled, true);
    assert.deepEqual(await ids(), [2]);
    if (kind === 'contest') {
      const option = byClass(root, 'contest-package-option')[0].children[0];
      option.checked = false; option.listeners.change();
      assert.deepEqual(checks().map(check => Boolean(check.checked)), [false, true]);
      assert.deepEqual(checks().map(check => Boolean(check.disabled)), [false, false]);
      assert.deepEqual(await ids(), [2]);
    }
  });
}
