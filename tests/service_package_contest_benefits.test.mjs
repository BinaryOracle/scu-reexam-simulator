import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const source = await readFile(new URL('../app/static/service-packages.js', import.meta.url), 'utf8');

test('package editor configures automatic access to selected contests', () => {
  assert.match(source, /自动开放的上机比赛/);
  assert.match(source, /api\('\/admin\/contests'\)/);
  assert.match(source, /contest_ids: contestOptionsLoaded/);
  assert.match(source, /购买本套餐后自动获得参赛权限/);
});
