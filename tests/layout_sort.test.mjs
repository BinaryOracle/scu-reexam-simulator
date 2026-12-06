import assert from 'node:assert/strict';
import test from 'node:test';
import { bindLayoutSort } from '../app/static/layout-sort.mjs';

function fixture() {
  const handlers = {};
  const rows = Array.from({ length: 4 }, (_, index) => {
    const classes = new Set();
    const row = { index, classList: { add: value => classes.add(value), remove: (...values) => values.forEach(value => classes.delete(value)) },
      classes, contains: node => node === row.handle, getBoundingClientRect: () => ({ top: index * 100, height: 100 }) };
    row.handle = { disabled: false, focus() {}, setAttribute() {},
      hasPointerCapture: () => false, setPointerCapture() {},
      closest: selector => selector === '.layout-drag-handle' ? row.handle : row };
    return row;
  });
  const list = { children: rows, addEventListener: (name, handler) => handlers[name] = handler,
    removeEventListener: name => delete handlers[name] };
  const moves = [], messages = [];
  const cleanup = bindLayoutSort(list, (...args) => moves.push(args), message => messages.push(message));
  const send = (name, index, values = {}) => {
    let prevented = false;
    handlers[name]({ target: rows[index].handle, button: 0, pointerId: 1, clientY: index * 100 + 50,
      preventDefault() { prevented = true; }, ...values });
    return prevented;
  };
  return { rows, handlers, moves, messages, cleanup, send };
}

globalThis.window = { innerHeight: 800, requestAnimationFrame: () => 1, cancelAnimationFrame() {} };

test('dragging from first to last changes order only after release', () => {
  const f = fixture();
  f.send('pointerdown', 0);
  f.send('pointermove', 0, { clientY: 390 });
  assert.deepEqual(f.moves, []);
  assert.equal(f.rows[3].classes.has('layout-drop-after'), true);
  f.send('pointerup', 0, { clientY: 390 });
  assert.deepEqual(f.moves, [[0, 3]]);
  assert.ok(f.rows.every(row => row.classes.size === 0));
});

test('last item can be dragged to first, while releasing in the same position leaves order untouched', () => {
  const f = fixture();
  f.send('pointerdown', 3);
  f.send('pointermove', 3, { clientY: 1 });
  f.send('pointerup', 3, { clientY: 1 });
  assert.deepEqual(f.moves, [[3, 0]]);
  const stationary = fixture();
  stationary.send('pointerdown', 1);
  stationary.send('pointermove', 1, { clientY: 160 });
  stationary.send('pointerup', 1, { clientY: 160 });
  assert.deepEqual(stationary.moves, []);
});

test('pointer cancellation and Escape discard the proposed move', () => {
  for (const cancel of ['pointercancel', 'lostpointercapture', 'keydown']) {
    const f = fixture();
    f.send('pointerdown', 0);
    f.send('pointermove', 0, { clientY: 390 });
    f.send(cancel, 0, { key: 'Escape' });
    assert.deepEqual(f.moves, []);
    assert.ok(f.rows.every(row => row.classes.size === 0));
  }
});

test('keyboard sorting is bounded and commits only on confirmation', () => {
  const f = fixture();
  f.send('keydown', 0, { key: ' ' });
  f.send('keydown', 0, { key: 'ArrowUp' });
  for (let i = 0; i < 6; i++) f.send('keydown', 0, { key: 'ArrowDown' });
  assert.deepEqual(f.moves, []);
  f.send('keydown', 0, { key: 'Enter' });
  assert.deepEqual(f.moves, [[0, 3]]);
  assert.ok(f.messages.some(message => message.includes('第 4 项')));
});

test('controls, nested list handles, disabled handles and other pointers do not reorder the parent list', () => {
  const f = fixture();
  f.send('pointerdown', 0, { target: { closest: () => null } });
  f.send('pointermove', 0, { clientY: 390 });
  f.send('pointerup', 0, { clientY: 390 });
  f.rows[0].handle.disabled = true;
  f.send('pointerdown', 0);
  f.rows[0].handle.disabled = false;
  f.send('pointermove', 0, { clientY: 390 });
  f.send('pointerup', 0, { clientY: 390 });
  const nested = { closest: () => ({}) };
  f.send('pointerdown', 0, { target: { closest: () => nested } });
  f.send('pointerdown', 0);
  f.send('pointermove', 0, { pointerId: 2, clientY: 390 });
  f.send('pointerup', 0, { pointerId: 2, clientY: 390 });
  assert.deepEqual(f.moves, []);
  f.cleanup();
  assert.equal(Object.keys(f.handlers).length, 0);
});
