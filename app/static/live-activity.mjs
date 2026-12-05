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
