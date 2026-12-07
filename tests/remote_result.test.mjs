import assert from 'node:assert/strict';
import test from 'node:test';

// A missing controller is the behavior this regression starts from.
const feedbackModule = await import('../app/static/remote-result.mjs').catch(error => {
  if (error.code !== 'ERR_MODULE_NOT_FOUND') throw error;
  return {};
});
function fixture() {
  assert.equal(typeof feedbackModule.createSubmissionFeedback, 'function', 'remote verdict feedback is available');
  const renders = []; let activations = 0; let active = true;
  const view = feedbackModule.createSubmissionFeedback({
    render: (...args) => renders.push(args),
    activate: () => activations++,
    isActive: () => active,
  });
  const attempt = view.start('洛谷'); view.bind(attempt, 15);
  return { view, attempt, renders, get activations() { return activations; }, deactivate() { active = false; } };
}
for (const [status, effect] of [['Accepted', 'fireworks'], ['Wrong Answer', 'flower'], ['Submission Failed', 'bomb']]) {
  test(`${status} appears in the results pane and animates once`, () => {
    const f = fixture();
    const result = { id: 15, status, detail: '通过测试用例数：3 / 5' };
    f.view.update(result);
    assert.deepEqual(f.renders.at(-1), [result, { effect, animate: true }]);
    assert.equal(f.activations, 2);
    const count = f.renders.length;
    f.view.update(result); f.view.update({ id: 15, status: 'Submitted' });
    assert.equal(f.renders.length, count, 'duplicate callbacks and late pending states do not replay effects');
  });
}
test('waiting and judging are visible without a success or failure animation', () => {
  const f = fixture();
  assert.equal(f.renders[0][0].status, 'Sending');
  for (const status of ['Waiting for browser extension', 'Submitted', 'Judging']) {
    f.view.update({ id: 15, status });
    assert.deepEqual(f.renders.at(-1)[1], { effect: null, animate: false });
  }
  f.view.update({ id: 15, status: 'Submitted' });
  assert.equal(f.renders.at(-1)[0].status, 'Judging');
});
test('compiler and runtime failures use bombs while resource limits use wilted flowers', () => {
  for (const [status, effect] of [['Compile Error', 'bomb'], ['Runtime Error', 'bomb'], ['Judge Error', 'bomb'],
    ['System Error', 'bomb'], ['Time Limit Exceeded', 'flower'], ['Memory Limit Exceeded', 'flower'], ['Output Limit Exceeded', 'flower']]) {
    const f = fixture(); f.view.update({ id: 15, status });
    assert.equal(f.renders.at(-1)[0].status, status);
    assert.deepEqual(f.renders.at(-1)[1], { effect, animate: true });
  }
});
test('request failures display the actionable error even without a saved record', () => {
  const f = fixture(); f.view.fail(f.attempt, '没有收到洛谷插件响应，请检查扩展。');
  assert.equal(f.renders.at(-1)[0].status, 'Submission Failed');
  assert.match(f.renders.at(-1)[0].detail, /检查扩展/);
  assert.deepEqual(f.renders.at(-1)[1], { effect: 'bomb', animate: true });
});
test('a synchronization failure after acceptance is distinct and can recover to a verdict', () => {
  const f = fixture();
  f.view.update({ id: 15, status: 'Submitted', remote_submission_id: '888' });
  f.view.fail(f.attempt, '本站暂未同步，请先检查记录。', { received: true });
  assert.equal(f.renders.at(-1)[0].status, 'Sync Error');
  f.view.update({ id: 15, status: 'Accepted', remote_submission_id: '888' });
  assert.equal(f.renders.at(-1)[1].effect, 'fireworks');
});
test('an older submission cannot overwrite a newer submission or local run', () => {
  const f = fixture(); const next = f.view.start('洛谷'); f.view.bind(next, 16);
  const count = f.renders.length;
  f.view.update({ id: 15, status: 'Accepted' }); f.view.fail(f.attempt, 'older error');
  assert.equal(f.renders.length, count);
  f.view.clear(); f.view.update({ id: 16, status: 'Wrong Answer' });
  assert.equal(f.renders.length, count);
});
test('navigation or logout suppresses callbacks and animations', () => {
  const f = fixture(); const count = f.renders.length; f.deactivate();
  f.view.update({ id: 15, status: 'Accepted' }); f.view.fail(f.attempt, 'error');
  assert.equal(f.renders.length, count);
});
test('a late transport failure does not replace an already confirmed verdict', () => {
  const f = fixture(); f.view.update({ id: 15, status: 'Accepted' });
  const count = f.renders.length; f.view.fail(f.attempt, '插件响应超时');
  assert.equal(f.renders.length, count);
});

class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.dataset = {}; this.style = { setProperty() {} }; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(name, value) { this[name] = value; }
  find(predicate) { return predicate(this) ? this : this.children.map(node => node.find(predicate)).find(Boolean); }
}
function renderFixture(result, options) {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => new Element(tag) };
  try {
    const target = new Element('div'); feedbackModule.renderRemoteResult(target, result, options); return target;
  } finally { globalThis.document = previous; }
}
test('remote diagnostics are text and no test counts are invented', () => {
  const detail = '<img src=x onerror=alert(1)>\n编译信息';
  const target = renderFixture({ id: 15, status: 'Compile Error', detail });
  assert.equal(target.find(node => node.className === 'remote-result-detail').textContent, detail);
  assert.equal(target.find(node => node.className === 'remote-result-count'), undefined);
  assert.ok(target.find(node => node.textContent === '编译错误'));
  assert.equal(target.find(node => node.tag === 'img'), undefined);
});
test('remote counts use the platform statistics while verdict stays prominent', () => {
  const target = renderFixture({ id: 15, status: 'Wrong Answer', detail: '通过测试用例数：3 / 5\n测试点 #4：WA' }, { effect: 'flower', animate: true });
  assert.ok(target.find(node => node.textContent === '通过测试点 3 / 5'));
  assert.ok(target.find(node => node.textContent === '答案错误'));
  assert.ok(target.find(node => typeof node.className === 'string' && node.className.includes('effect-flower is-animated')));
});
