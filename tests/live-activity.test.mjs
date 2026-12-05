import assert from 'node:assert/strict';
import test from 'node:test';
import { positionWithinBounds, presenceActivities } from '../app/static/live-activity.mjs';

test('host activity feed records new hand and share requests once per request transition', () => {
  const first = presenceActivities(new Map(), [
    { user_id: 2, username: '学员甲', hand: true },
    { user_id: 3, username: '学员乙', request_share: true },
  ]);
  assert.deepEqual(first.activities.map(({ type, username }) => [type, username]), [
    ['hand', '学员甲'], ['share', '学员乙'],
  ]);

  const stillPending = presenceActivities(first.next, [
    { user_id: 2, username: '学员甲', hand: true },
    { user_id: 3, username: '学员乙', request_share: true },
  ]);
  assert.deepEqual(stillPending.activities, []);

  const cleared = presenceActivities(stillPending.next, [
    { user_id: 2, username: '学员甲', hand: false },
    { user_id: 3, username: '学员乙', request_share: false },
  ]);
  const repeated = presenceActivities(cleared.next, [
    { user_id: 2, username: '学员甲', hand: true },
    { user_id: 3, username: '学员乙', request_share: true },
  ]);
  assert.deepEqual(repeated.activities.map(({ type }) => type), ['hand', 'share']);
});

test('floating activity panel position stays inside the classroom viewport while dragging or resizing', () => {
  assert.deepEqual(positionWithinBounds(280, 170, 220, 150, { width: 500, height: 300 }), { left: 268, top: 138 });
  assert.deepEqual(positionWithinBounds(-30, -20, 220, 150, { width: 500, height: 300 }), { left: 12, top: 12 });
});
