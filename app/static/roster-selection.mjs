/** Match one roster search against the account's supported identity fields. */
export function filterRosterUsers(users, query) {
  const needle = query.trim().toLocaleLowerCase();
  if (!needle) return users;
  return users.filter(user => [user.username, user.email, user.feishu_mobile, user.wechat_contact]
    .some(value => String(value || '').toLocaleLowerCase().includes(needle)));
}

/** Toggle filtered manual grants without changing automatic members' saved grants. */
export function toggleFilteredRosterSelection(selected, filteredUsers, automaticIds = new Set()) {
  const selectable = filteredUsers.filter(user => !automaticIds.has(user.id));
  if (!selectable.length) return false;
  const clear = selectable.every(user => selected.has(user.id));
  for (const user of selectable) {
    if (clear) selected.delete(user.id);
    else selected.add(user.id);
  }
  return !clear;
}
