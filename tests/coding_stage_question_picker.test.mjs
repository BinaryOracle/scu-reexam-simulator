import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const uiSource = readFileSync(new URL('../app/static/ui.js', import.meta.url), 'utf8');
const adminSource = readFileSync(new URL('../app/static/coding-admin.js', import.meta.url), 'utf8');

function pickerEnvironment(submit = async () => ({ added: 1 })) {
  class Element {
    constructor(tag) {
      Object.assign(this, { tag, children: [], listeners: {}, disabled: false, isConnected: true, value: '' });
      this.classList = { add() {}, remove() {} };
    }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.children = nodes; }
    setAttribute(name, value) { this[name] = value; }
    removeAttribute(name) { delete this[name]; }
    addEventListener(name, action) { (this.listeners[name] ||= []).push(action); }
    async fire(name) { for (const action of this.listeners[name] || []) await action(); }
    async click() { if (!this.disabled) await this.fire('click'); }
  }
  const body = new Element('body'), footer = new Element('footer'), dialog = new Element('dialog');
  const calls = [], notices = [];
  let added = false;
  const context = vm.createContext({
    document: { createElement: tag => new Element(tag) },
    codingDialog: () => ({ dialog, body, footer }),
    stages: [{ id: 'target', title: '历年上机考试真题' }],
    valid: () => true,
    notify: (...args) => notices.push(args),
    badge: text => Object.assign(new Element('span'), { textContent: text }),
    emptyState: text => Object.assign(new Element('p'), { textContent: text }),
    renderPagination() {}, URLSearchParams, setTimeout, clearTimeout,
    api: async (path, options) => {
      calls.push({ path, options });
      if (options?.method === 'POST') {
        const result = await submit(); added = true; return result;
      }
      return { items: [{ id: 42, title: '交换链表中的节点', primary_stage_id: 'source',
        primary_stage_title: '数据结构与排序', difficulty: 2, in_stage: added }], total: 1 };
    },
  });
  vm.runInContext(uiSource.slice(0, uiSource.indexOf('let dialogQueue'))
    .replace(/export /g, ''), context);
  // Use the real button/run functions, including disabling controls before callbacks.
  context.notify = (...args) => notices.push(args);
  const filter = adminSource.slice(adminSource.indexOf('function filterSelect('), adminSource.indexOf('function renderQuestionControls('));
  const manage = adminSource.slice(adminSource.indexOf('function manageStageQuestions('), adminSource.indexOf('function editStage('));
  vm.runInContext(`${filter}\n${manage}`, context);
  const descendants = root => root.children.flatMap(child => [child, ...descendants(child)]);
  return { body, footer, calls, notices,
    open: () => context.manageStageQuestions({ id: 'target', title: '历年上机考试真题' }, 1, 7),
    add: () => footer.children.find(node => node.textContent === '加入所选题目'),
    checkbox: () => descendants(body).find(node => node.type === 'checkbox'),
  };
}

test('adding selected questions sends their IDs and refreshes membership', async () => {
  const env = pickerEnvironment(); await env.open();
  const add = env.add(); assert.equal(add.disabled, true);
  const checkbox = env.checkbox(); checkbox.checked = true; await checkbox.fire('change');
  assert.equal(add.disabled, false); await add.click();
  const submissions = env.calls.filter(call => call.options?.method === 'POST');
  assert.equal(submissions.length, 1);
  assert.equal(submissions[0].path, '/admin/coding/stages/target/questions');
  assert.deepEqual(JSON.parse(submissions[0].options.body), { question_ids: [42] });
  assert.equal(env.checkbox(), undefined);
  assert.equal(add.disabled, true);
  assert.match(env.notices[0][0], /已将 1 道题加入题单/);
});

test('a failed add preserves the selection and permits retry without duplicate requests', async () => {
  let reject, resolve;
  let attempts = 0;
  const env = pickerEnvironment(() => {
    attempts++;
    return new Promise((ok, fail) => { resolve = ok; reject = fail; });
  });
  await env.open();
  const checkbox = env.checkbox(); checkbox.checked = true; await checkbox.fire('change');
  const add = env.add(); const first = add.click();
  assert.equal(attempts, 1); assert.equal(add.disabled, true);
  await add.click(); assert.equal(attempts, 1);
  reject(new Error('网络暂时不可用')); await first;
  assert.equal(add.disabled, false); assert.equal(checkbox.checked, true);
  assert.match(env.notices[0][0], /网络暂时不可用/);
  const retry = add.click(); assert.equal(attempts, 2);
  resolve({ added: 1 }); await retry;
  assert.equal(add.disabled, true);
});
