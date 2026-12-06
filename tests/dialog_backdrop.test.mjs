import assert from 'node:assert/strict';
import test from 'node:test';
import {closeOnlyAfterBackdropPress} from '../app/static/dialog-backdrop.mjs';

function makeDialog() {
  const listeners = new Map();
  const dialog = {closed: 0, addEventListener(type, listener) { listeners.set(type, listener); },
    getBoundingClientRect() { return {left: 10, right: 110, top: 10, bottom: 110}; },
    close() { this.closed++; }};
  const dispatch = (type, props) => listeners.get(type)(props);
  return {dialog, dispatch};
}

test('backdrop click closes only when both pointer press and click originate on backdrop', () => {
  const {dialog, dispatch} = makeDialog(); closeOnlyAfterBackdropPress(dialog);
  dispatch('pointerdown', {target: dialog, clientX: 5, clientY: 50});
  dispatch('click', {target: dialog, clientX: 5, clientY: 50});
  assert.equal(dialog.closed, 1);
});

test('dragging a text selection from inside the dialog out does not dismiss it', () => {
  const {dialog, dispatch} = makeDialog(); const input = {};
  closeOnlyAfterBackdropPress(dialog);
  dispatch('pointerdown', {target: input, clientX: 40, clientY: 50});
  dispatch('click', {target: dialog, clientX: 5, clientY: 50});
  assert.equal(dialog.closed, 0);
});
