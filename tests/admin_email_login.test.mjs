import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

const source = await readFile(new URL('../app/static/app.js', import.meta.url), 'utf8');
const loginSource = source.slice(source.indexOf('let loginMethod ='), source.indexOf('$("togglePassword").addEventListener'));

function loginFixture(adminMode) {
  const elements = new Map(), calls = [];
  const $ = id => {
    if (!elements.has(id)) elements.set(id, {
      value: '', hidden: false, disabled: false, dataset: {}, listeners: {}, attributes: {},
      classList: { add() {}, remove() {} },
      addEventListener(name, callback) { this.listeners[name] = callback; },
      setAttribute(name, value) { this.attributes[name] = value; },
      querySelectorAll() { return []; },
      reportValidity() { return true; }, focus() {},
    });
    return elements.get(id);
  };
  const state = { adminMode, token: null };
  vm.runInNewContext(loginSource, {
    $, state, Date, setInterval: () => 1, clearInterval() {},
    api: async (path, options) => {
      calls.push({ path, payload: JSON.parse(options.body) });
      return path.endsWith('/code') ? { retry_after: 60 } : { token: 'test-token', is_admin: adminMode };
    },
    sessionStorage: { setItem() {} }, enterWorkspace: async () => {},
  });
  return { $, calls, state };
}

test('admin email mode offers existing-admin login and omits signup invitation', async () => {
  const { $, calls, state } = loginFixture(true);
  assert.equal($('loginMethods').hidden, false);
  assert.equal($('loginInvitationFields').hidden, true);
  assert.equal($('loginInvitationCode').disabled, true);
  assert.match($('loginAccountNote').textContent, /已绑定的管理员邮箱/);
  $('emailLoginMethod').listeners.click();
  assert.equal($('emailLoginFields').disabled, false);
  assert.equal($('passwordLoginFields').disabled, true);
  $('loginEmail').value = 'admin@example.com';
  $('loginCode').value = '123456';
  await $('sendEmailCode').listeners.click();
  await $('loginForm').listeners.submit({ preventDefault() {} });
  assert.deepEqual(calls, [
    { path: '/auth/admin/email/code', payload: { email: 'admin@example.com' } },
    { path: '/auth/admin/email/login', payload: { email: 'admin@example.com', code: '123456' } },
  ]);
  assert.equal(state.token, 'test-token');
});

test('front-office email login retains registration and invitation behavior', async () => {
  const { $, calls } = loginFixture(false);
  $('loginEmail').value = 'student@example.com';
  $('loginCode').value = '123456';
  $('loginInvitationCode').value = 'invite-code';
  await $('sendEmailCode').listeners.click();
  await $('loginForm').listeners.submit({ preventDefault() {} });
  assert.deepEqual(calls, [
    { path: '/auth/email/code', payload: { email: 'student@example.com' } },
    { path: '/auth/email/login', payload: { email: 'student@example.com', code: '123456', invitation_code: 'invite-code' } },
  ]);
});

test('admin password login remains available as the initial method', async () => {
  const { $, calls } = loginFixture(true);
  assert.equal($('passwordLoginFields').disabled, false);
  $('username').value = 'manager';
  $('password').value = 'password123';
  await $('loginForm').listeners.submit({ preventDefault() {} });
  assert.deepEqual(calls, [{ path: '/login', payload: { username: 'manager', password: 'password123' } }]);
});
