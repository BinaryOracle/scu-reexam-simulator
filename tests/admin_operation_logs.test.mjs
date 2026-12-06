import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const access = await import('../app/static/admin-access.js');
test('audit history is root-only and precedes system settings', () => {
  for (const user of [{is_admin: false}, {is_admin: true, admin_permissions: Object.values(access.ADMIN_VIEW_PERMISSIONS)}]) {
    assert.equal(access.adminAllowedViews(user).includes('operationLogs'), false);
  }
  const views = access.adminAllowedViews({is_admin: true, is_superadmin: true});
  assert.equal(views.at(-3), 'operationLogs');
  assert.equal(views.at(-2), 'systemSettings');
});

const source = (await readFile(new URL('../app/static/admin-operation-logs.js', import.meta.url), 'utf8'))
  .replace(/^import .*;\n/gm, '').replace(/\bexport /g, '');
const catalog = {actors: [{id: 2, label: 'manager'}], modules: [{id: 'users', label: '用户管理'}],
  categories: [{id: 'read', label: '查看与查询'}], outcomes: [{id: 'success', label: '成功'}], timezone: 'Asia/Shanghai'};
const entry = {id: 7, created: 1800000000, actor_id: 2, actor_username: 'manager', actor_role: 'admin',
  module_label: '用户管理', action: '修改', object_ref: 'uid=3', outcome: 'success', outcome_label: '成功',
  request_id: 'safe-request-id', route: '/api/admin/users/{uid}', method: 'PATCH', status_code: 200, duration_ms: 10};
const result = {items: [entry], total: 25, page: 1, page_size: 20, snapshot_id: 8, timezone: 'Asia/Shanghai'};

function environment(handler = async path => path.endsWith('/filters') ? catalog : result) {
  class Element {
    constructor(tag, text = '', className = '') {
      Object.assign(this, {tag, textContent: text, className, children: [], listeners: {}, hidden: false, value: '', disabled: false, dataset: {}});
    }
    append(...nodes) { for (const node of nodes) {node.parent = this; this.children.push(node);} }
    replaceChildren(...nodes) {this.children = []; this.append(...nodes);}
    setAttribute(name, value) {this[name] = value;}
    addEventListener(name, listener) {(this.listeners[name] ||= []).push(listener);}
    async fire(name) {await Promise.all((this.listeners[name] || []).map(fn => fn({preventDefault() {}})));}
    async click() {if (!this.disabled) {if (this.action) await this.action(); else await this.fire('click');}}
    querySelectorAll(selector) {
      const matches = node => selector.startsWith('.') ? node.className.split(' ').includes(selector.slice(1)) : node.tag === selector;
      return this.children.flatMap(node => [...(matches(node) ? [node] : []), ...node.querySelectorAll(selector)]);
    }
    querySelector(selector) {return this.querySelectorAll(selector)[0] || null;}
    showModal() {this.open = true;}
    close() {this.open = false; this.fire('close');}
    remove() {if (this.parent) this.parent.children = this.parent.children.filter(node => node !== this);}
    focus() {}
  }
  const body = new Element('body'), root = new Element('section'); body.append(root);
  const state = {token: 'root-token', adminMode: true, user: {is_admin: true, is_superadmin: true}};
  const calls = [], notices = [], confirmations = [];
  const confirmation = {answer: true};
  function byId(node, id) {if (node.id === id) return node; for (const child of node.children) {const found = byId(child, id); if (found) return found;} return null;}
  root.id = 'operationLogs';
  const context = vm.createContext({state, $: id => byId(body, id),
    el: (...args) => new Element(...args),
    button: (text, action, className) => {const node = new Element('button', text, className); node.action = action; return node;},
    api: async (path, options) => {calls.push(path); return handler(path, options);},
    confirmAction: async (message, options) => {confirmations.push({message, options}); return confirmation.answer;},
    notify: (...args) => notices.push(args), document: {body, activeElement: null},
    URLSearchParams, Intl, Date, Math, AbortController,
  });
  vm.runInContext(source, context);
  return {context, root, body, state, calls, notices, confirmations, confirmation,
    find: text => body.querySelectorAll('button').find(node => node.textContent === text)};
}

test('filters reset paging and next page keeps the snapshot until refresh', async () => {
  const env = environment(); await env.context.refreshOperationLogs();
  assert.ok(env.find('详情'));
  await env.find('下一页').click();
  assert.match(env.calls.at(-1), /page=2/);
  assert.match(env.calls.at(-1), /snapshot_id=8/);
  const select = env.root.querySelectorAll('select')[0]; select.value = '2';
  await env.root.querySelector('form').fire('submit');
  assert.match(env.calls.at(-1), /actor_id=2/);
  assert.match(env.calls.at(-1), /page=1/);
  assert.doesNotMatch(env.calls.at(-1), /snapshot_id/);
  await env.find('重置').click();
  assert.doesNotMatch(env.calls.at(-1), /actor_id/);
});

test('details load safely and are removed on leaving the page', async () => {
  const env = environment(async path => path.endsWith('/filters') ? catalog : path.endsWith('/7') ? entry : result);
  await env.context.refreshOperationLogs(); await env.find('详情').click();
  const dialog = env.body.querySelector('dialog'); assert.equal(dialog.open, true);
  assert.ok(dialog.querySelectorAll('dd').some(node => node.textContent === 'safe-request-id'));
  env.context.clearOperationLogs();
  assert.equal(env.body.querySelector('dialog'), null);
});

test('failed loading offers retry and does not erase selected filters', async () => {
  let fail = true;
  const env = environment(async path => {
    if (path.endsWith('/filters')) return catalog;
    if (fail) throw new Error('网络暂时不可用');
    return result;
  });
  await env.context.refreshOperationLogs();
  assert.ok(env.find('重试'));
  fail = false; await env.find('重试').click();
  assert.ok(env.find('详情'));
});

test('stale list response and denied identities cannot repopulate cleared content', async () => {
  let resolve;
  const pending = new Promise(done => {resolve = done;});
  const env = environment(async path => path.endsWith('/filters') ? catalog : pending);
  const loading = env.context.refreshOperationLogs();
  for (let n = 0; n < 8; n++) await Promise.resolve();
  env.context.clearOperationLogs(); env.root.hidden = true;
  resolve(result); await loading;
  assert.equal(env.find('详情'), undefined);
  env.state.user.is_superadmin = false; env.root.hidden = false;
  const count = env.calls.length; await env.context.refreshOperationLogs();
  assert.equal(env.calls.length, count);
});

test('invalid date submission cancels an older response before showing validation', async () => {
  let resolve, defer = false;
  const pending = new Promise(done => {resolve = done;});
  const env = environment(async path => path.endsWith('/filters') ? catalog : defer ? pending : result);
  await env.context.refreshOperationLogs();
  defer = true; const refresh = env.find('刷新记录').click();
  const dates = env.root.querySelectorAll('input'); dates[0].value = '2026-12-08'; dates[1].value = '2026-12-01';
  await env.root.querySelector('form').fire('submit');
  resolve(result); await refresh;
  assert.equal(env.find('详情'), undefined);
  assert.ok(env.root.querySelectorAll('h3').some(node => node.textContent === '日期范围有误'));
});


test('single deletion previews the count and cancellation never mutates', async () => {
  const writes = [];
  const env = environment(async (path, options) => {
    if (path.endsWith('/filters')) return catalog;
    if (path.endsWith('/deletion-preview')) return {count: 1, snapshot_id: 8};
    if (path.endsWith('/delete')) {writes.push(JSON.parse(options.body)); return {deleted_count: 1};}
    return result;
  });
  await env.context.refreshOperationLogs();
  env.confirmation.answer = false;
  await env.find('删除').click();
  assert.equal(writes.length, 0);
  assert.match(env.confirmations[0].message, /1 条/);
  env.confirmation.answer = true;
  await env.find('删除').click();
  assert.deepEqual(writes, [{mode: 'selected', entry_ids: [7], snapshot_id: 8, expected_count: 1}]);
  assert.match(env.notices[0][0], /已删除 1 条/);
});

test('select current page updates batch controls and clears selection after paging', async () => {
  const writes = [];
  const env = environment(async (path, options) => {
    if (path.endsWith('/filters')) return catalog;
    if (path.endsWith('/deletion-preview')) return {count: 1, snapshot_id: 8};
    if (path.endsWith('/delete')) {writes.push(JSON.parse(options.body)); return {deleted_count: 1};}
    return result;
  });
  await env.context.refreshOperationLogs();
  assert.equal(env.find('删除所选').disabled, true);
  let checkbox = env.root.querySelectorAll('input').find(node => node.type === 'checkbox');
  checkbox.checked = true; await checkbox.fire('change');
  assert.equal(env.find('删除所选').disabled, false);
  await env.find('删除所选').click();
  assert.deepEqual(writes[0].entry_ids, [7]);
  assert.equal(env.find('删除所选').disabled, true);
  checkbox = env.root.querySelectorAll('input').find(node => node.type === 'checkbox');
  checkbox.checked = true; await checkbox.fire('change');
  await env.find('下一页').click();
  assert.equal(env.find('删除所选').disabled, true);
});

test('time cleanup requires both dates and sends a frozen count and explicit date range', async () => {
  const writes = [];
  const env = environment(async (path, options) => {
    if (path.endsWith('/filters')) return catalog;
    if (path.endsWith('/deletion-preview')) return {count: 5, snapshot_id: 8};
    if (path.endsWith('/delete')) {writes.push(JSON.parse(options.body)); return {deleted_count: 5};}
    return result;
  });
  await env.context.refreshOperationLogs();
  await env.find('按时间范围删除').click();
  await env.find('查询并确认删除').click();
  assert.equal(env.calls.some(path => path.endsWith('/deletion-preview')), false);
  const dates = env.body.querySelector('dialog').querySelectorAll('input');
  dates[0].value = '2026-12-01'; dates[1].value = '2026-12-06';
  await env.find('查询并确认删除').click();
  assert.deepEqual(writes[0], {mode: 'time', start_date: '2026-12-01', end_date: '2026-12-06', snapshot_id: 8, expected_count: 5});
  assert.match(env.confirmations[0].message, /5 条/);
  assert.equal(env.body.querySelector('dialog'), null);
});

test('a rejected or stale cleanup retains records and does not send an unintended mutation', async () => {
  let finishPreview;
  const env = environment(async path => {
    if (path.endsWith('/filters')) return catalog;
    if (path.endsWith('/deletion-preview')) return new Promise(resolve => {finishPreview = resolve;});
    return result;
  });
  await env.context.refreshOperationLogs();
  const pending = env.find('删除').click();
  env.context.clearOperationLogs();
  finishPreview({count: 1, snapshot_id: 8}); await pending;
  assert.equal(env.calls.some(path => path.endsWith('/delete')), false);
  assert.equal(env.confirmations.length, 0);
});

test('cleanup conflict reports the server guidance and re-enables retry without removing rows', async () => {
  const env = environment(async path => {
    if (path.endsWith('/filters')) return catalog;
    if (path.endsWith('/deletion-preview')) return {count: 1, snapshot_id: 8};
    if (path.endsWith('/delete')) throw new Error('待删除记录已变化，请重新查询并确认后再删除。');
    return result;
  });
  await env.context.refreshOperationLogs();
  await env.find('删除').click();
  assert.ok(env.find('详情'));
  assert.equal(env.find('删除').disabled, false);
  assert.match(env.notices[0][0], /重新查询并确认/);
});

test('deleting the last record on a page returns to the preceding page', async () => {
  let removed = false;
  const env = environment(async path => {
    if (path.endsWith('/filters')) return catalog;
    if (path.endsWith('/deletion-preview')) return {count: 1, snapshot_id: 8};
    if (path.endsWith('/delete')) {removed = true; return {deleted_count: 1};}
    return {...result, total: removed ? 20 : 21, items: removed && path.includes('page=2') ? [] : [entry]};
  });
  await env.context.refreshOperationLogs();
  await env.find('下一页').click();
  await env.find('删除').click();
  assert.match(env.calls.at(-1), /page=1/);
  assert.equal(env.find('下一页').disabled, true);
});

test('an empty time range shows feedback inside its active dialog', async () => {
  const env = environment(async path => path.endsWith('/filters') ? catalog : path.endsWith('/deletion-preview') ? {count: 0, snapshot_id: 8} : result);
  await env.context.refreshOperationLogs();
  await env.find('按时间范围删除').click();
  const dialog = env.body.querySelector('dialog'), dates = dialog.querySelectorAll('input');
  dates[0].value = '2020-01-01'; dates[1].value = '2020-01-02';
  await env.find('查询并确认删除').click();
  assert.match(dialog.querySelector('.audit-delete-error').textContent, /没有可删除/);
  assert.equal(env.confirmations.length, 0);
});
