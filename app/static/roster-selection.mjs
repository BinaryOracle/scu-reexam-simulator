/** Match one roster search against the account's supported identity fields. */
export function filterRosterUsers(users, query) {
  const needle = query.trim().toLocaleLowerCase();
  if (!needle) return users;
  return users.filter(user => [user.username, user.email, user.feishu_mobile, user.wechat_contact]
    .some(value => String(value || '').toLocaleLowerCase().includes(needle)));
}

/** Select all filtered users, or clear only them when they are already selected. */
export function toggleFilteredRosterSelection(selected, filteredUsers) {
  if (!filteredUsers.length) return false;
  const clear = filteredUsers.every(user => selected.has(user.id));
  for (const user of filteredUsers) {
    if (clear) selected.delete(user.id);
    else selected.add(user.id);
  }
  return !clear;
}
