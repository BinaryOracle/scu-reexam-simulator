"""Keep a user's WeChat ID and phone synchronized with the newest contact submission."""
import re
import time


def update_wechat(db, uid, wechat_id, wechat_mobile, source, updated_at=None):
    """Apply contact values to the user profile when their source update is newer."""
    stamp = time.time() if updated_at is None else updated_at
    fields = {
        'wechat_id': (wechat_id, 'wechat_id_updated_at', 'wechat_id_source'),
        'wechat_mobile': (wechat_mobile, 'wechat_mobile_updated_at', 'wechat_mobile_source'),
    }
    current = db.execute('SELECT wechat_id,wechat_mobile,wechat_id_updated_at,wechat_mobile_updated_at FROM users WHERE id=?', (uid,)).fetchone()
    if not current:
        return
    updates = {}
    changed_fields = []
    for column, (value, updated_column, source_column) in fields.items():
        if value is not None and stamp >= current[updated_column]:
            changed_fields.append(column)
            updates[column] = value
            updates[updated_column] = stamp
            updates[source_column] = source
    if updates:
        updates['wechat_last_updated'] = ','.join(changed_fields)
        assignments = ','.join(f'{column}=?' for column in updates)
        db.execute(f'UPDATE users SET {assignments} WHERE id=?', (*updates.values(), uid))
    db.execute('UPDATE users SET wechat_contact=CASE WHEN wechat_mobile<>\'\' THEN wechat_mobile ELSE wechat_id END WHERE id=?', (uid,))


def migrate_legacy(db):
    """Recover the newest independent contacts from stored purchase and rebate requests."""
    rows = db.execute('''SELECT user_id,created,wechat_id,wechat_mobile FROM package_interests
        UNION ALL
        SELECT user_id,created,wechat_id,wechat_mobile FROM rebate_requests
        ORDER BY created''').fetchall()
    latest = {}
    for row in rows:
        latest[row['user_id']] = row
    for uid, row in latest.items():
        current = db.execute('SELECT wechat_id_updated_at,wechat_mobile_updated_at FROM users WHERE id=?', (uid,)).fetchone()
        if not current or (current['wechat_id_updated_at'] and current['wechat_mobile_updated_at']):
            continue
        update_wechat(db, uid, row['wechat_id'], row['wechat_mobile'], '历史申请', row['created'])
    for row in db.execute('SELECT id,wechat_contact,wechat_id,wechat_mobile FROM users').fetchall():
        if row['wechat_id'] or row['wechat_mobile'] or not row['wechat_contact']:
            continue
        value = row['wechat_contact']
        if re.fullmatch(r'(?:1\d{10}|\+[1-9]\d{6,14})', value):
            db.execute('''UPDATE users SET wechat_mobile=?,wechat_mobile_updated_at=?,wechat_mobile_source='历史资料'
                WHERE id=?''', (value, time.time(), row['id']))
        else:
            db.execute('''UPDATE users SET wechat_id=?,wechat_id_updated_at=?,wechat_id_source='历史资料'
                WHERE id=?''', (value, time.time(), row['id']))
