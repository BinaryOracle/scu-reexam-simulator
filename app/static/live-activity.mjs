/** Detect newly raised hands and share requests from successive classroom presence snapshots. */
export function presenceActivities(previous, members) {
  const next = new Map();
  const activities = [];
  for (const member of members) {
    const prior = previous.get(member.user_id) || {};
    const current = { hand: Boolean(member.hand), share: Boolean(member.request_share) };
    if (current.hand && !prior.hand) activities.push({ type: 'hand', username: member.username });
    if (current.share && !prior.share) activities.push({ type: 'share', username: member.username });
    next.set(member.user_id, current);
  }
  return { activities, next };
}

/** Keep a floating classroom panel within the visible classroom area. */
export function positionWithinBounds(left, top, width, height, bounds, margin = 12) {
  const maxLeft = Math.max(margin, bounds.width - width - margin);
  const maxTop = Math.max(margin, bounds.height - height - margin);
  return {
    left: Math.min(maxLeft, Math.max(margin, left)),
    top: Math.min(maxTop, Math.max(margin, top)),
  };
}
