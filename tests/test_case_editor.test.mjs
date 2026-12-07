import assert from 'node:assert/strict';
import test from 'node:test';
import { createTestCaseEditor, renderRunResult } from '../app/static/test-case-editor.mjs';

class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.events = {}; this.classList = { add() {}, remove() {} }; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(name, value) { this[name] = value; }
  addEventListener(name, callback) { this.events[name] = callback; }
  find(predicate) { return predicate(this) ? this : this.children.map(node => node.find(predicate)).find(Boolean); }
  all(predicate) { return [...(predicate(this) ? [this] : []), ...this.children.flatMap(node => node.all(predicate))]; }
}

function fixture(stored = null, samples = [{ input: 'nums=[2,7], target=9', output: '[0,1]' }]) {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => new Element(tag), getElementById: () => null };
  let value = stored;
  const storage = () => ({ getItem: () => value, setItem: (_key, next) => { value = next; } });
  const options = { samples, key: 'scu:3:contest-cases:1', platform: 'leetcode', storage };
  const editor = createTestCaseEditor(options);
  return { editor, reload: () => createTestCaseEditor(options), close: () => { globalThis.document = previous; } };
}

test('autofills imported samples and rescues empty legacy drafts', () => {
  for (const stored of [null, '[]', '[{"input":"","output":""}]', '{invalid']) {
    const f = fixture(stored);
    try {
      assert.deepEqual(f.editor.read(), [{ input: 'nums=[2,7], target=9', output: '[0,1]' }]);
      const fields = f.editor.element.all(node => node.tag === 'textarea');
      assert.equal(fields[0].textContent, 'nums=[2,7], target=9');
      assert.equal(fields[1].textContent, '[0,1]');
    } finally { f.close(); }
  }
});

test('edits, adds, removes and persists custom cases without altering supplied samples', async () => {
  const samples = [{ input: '1', output: '2' }];
  const f = fixture(null, samples);
  try {
    const root = f.editor.element;
    const input = root.find(node => node['aria-label'] === '测试用例 1 输入');
    input.value = '100'; input.events.input();
    await root.find(node => node['aria-label'] === '添加测试用例').events.click();
    const added = root.find(node => node['aria-label'] === '测试用例 2 输入');
    added.value = '200'; added.events.input();
    assert.deepEqual(f.reload().read(), [{ input: '100', output: '2' }, { input: '200', output: '' }]);
    await root.find(node => node['aria-label'] === '删除测试用例 1').events.click();
    assert.deepEqual(f.editor.read(), [{ input: '200', output: '' }]);
    const snapshot = f.editor.read(); snapshot[0].input = 'changed';
    assert.equal(f.editor.read()[0].input, '200');
    assert.deepEqual(samples, [{ input: '1', output: '2' }]);
  } finally { f.close(); }
});

test('limits drafts to 50 cases and retains in-memory edits when storage is unavailable', () => {
  const f = fixture(JSON.stringify(Array.from({ length: 51 }, () => ({ input: '1', output: '1' }))));
  try {
    assert.equal(f.editor.read().length, 50);
    assert.equal(f.editor.element.find(node => node['aria-label'] === '添加测试用例').disabled, true);
    const editor = createTestCaseEditor({ samples: [], storage() { throw new Error('blocked'); } });
    const input = editor.element.find(node => node.tag === 'textarea');
    input.value = '3'; assert.doesNotThrow(() => input.events.input());
    assert.deepEqual(editor.read(), [{ input: '3', output: '' }]);
  } finally { f.close(); }
});

test('run results keep input, expected and actual output as inert text', () => {
  const f = fixture();
  try {
    const root = new Element('div');
    renderRunResult(root, { status: 'Wrong Answer', passed_cases: 0, total_cases: 1,
      cases: [{ status: 'Wrong Answer', input: '1', expected_output: '2', actual_output: '<img onerror=alert(1)>' }] });
    assert.deepEqual(root.all(node => node.tag === 'pre').map(node => node.textContent), ['1', '2', '<img onerror=alert(1)>']);
    assert.equal(root.find(node => node.tag === 'img'), undefined);
  } finally { f.close(); }
});
