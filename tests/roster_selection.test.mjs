import assert from 'node:assert/strict';
import test from 'node:test';
import {filterRosterUsers, toggleFilteredRosterSelection} from '../app/static/roster-selection.mjs';

const users = [
  {id: 1, username: 'alice', email: 'alice@example.com', feishu_mobile: '+8613800000001', wechat_contact: 'wx-alice'},
  {id: 2, username: 'bob', email: 'bob@example.com', feishu_mobile: '+8613800000002', wechat_contact: 'wx-bob'},
];

test('matches roster search against username, email, Feishu mobile and WeChat mobile', () => {
  for (const query of ['ALICE', 'bob@example.com', '+8613800000001', 'wx-bob']) {
    assert.equal(filterRosterUsers(users, query).length, 1, query);
  }
});

test('toggles all filtered users together without changing selections outside the filter', () => {
  const selected = new Set([2]);
  assert.equal(toggleFilteredRosterSelection(selected, [users[0]]), true);
  assert.deepEqual([...selected], [2, 1]);
  assert.equal(toggleFilteredRosterSelection(selected, [users[0]]), false);
  assert.deepEqual([...selected], [2]);
});

test('an empty filtered result does not select or clear any users', () => {
  const selected = new Set([2]);
  assert.equal(toggleFilteredRosterSelection(selected, []), false);
  assert.deepEqual([...selected], [2]);
});

test('batch selection skips automatic members without adding or removing manual grants', () => {
  for (const initial of [[], [1]]) {
    const selected = new Set(initial);
    const automatic = new Set([1]);
    assert.equal(toggleFilteredRosterSelection(selected, users, automatic), true);
    assert.deepEqual([...selected], [...initial, 2]);
    assert.equal(toggleFilteredRosterSelection(selected, users, automatic), false);
    assert.deepEqual([...selected], initial);
    assert.equal(toggleFilteredRosterSelection(selected, [users[0]], automatic), false);
    assert.deepEqual([...selected], initial);
  }
});
