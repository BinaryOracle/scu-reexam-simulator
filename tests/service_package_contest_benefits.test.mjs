import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const source = await readFile(new URL('../app/static/service-packages.js', import.meta.url), 'utf8');

test('package editor assigns courses while contests own their package access settings', async () => {
  assert.match(source, /course_ids: courseOptionsLoaded/);
  assert.doesNotMatch(source, /contest_ids/);
  const roster = await readFile(new URL('../app/static/contest-roster.js', import.meta.url), 'utf8');
  assert.match(roster, /api\("\/admin\/contest-package-options"\)/);
  assert.match(roster, /选择套餐后，拥有该套餐的用户会自动获得本场比赛权限/);
  const contest = await readFile(new URL('../app/static/contest.js', import.meta.url), 'utf8');
  assert.match(contest, /package_ids: contestPackageIds\(\)/);
});
