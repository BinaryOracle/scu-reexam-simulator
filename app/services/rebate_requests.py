"""Private cash-rebate applications with immutable purchase snapshots and durable mail delivery."""
import hashlib
import json
import logging
import secrets
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from app.config import load_config
from app.db import connect
from app.services import email_auth, service_packages

_logger = logging.getLogger(__name__)


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS rebate_requests(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        referred_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        username TEXT NOT NULL, referred_username TEXT NOT NULL,
        snapshot_key TEXT NOT NULL, details TEXT NOT NULL,
        amount_fen INTEGER NOT NULL CHECK(amount_fen>0),
        contact_type TEXT NOT NULL CHECK(contact_type IN ('wechat','phone')), contact TEXT NOT NULL,
        wechat_id TEXT NOT NULL DEFAULT '', wechat_mobile TEXT NOT NULL DEFAULT '',
        notification_kind TEXT NOT NULL DEFAULT 'new' CHECK(notification_kind IN ('new','contact_update')),
        created REAL NOT NULL, queued_at REAL NOT NULL,
        notification_email TEXT NOT NULL, message_id TEXT NOT NULL UNIQUE,
        mail_status TEXT NOT NULL DEFAULT 'pending'
            CHECK(mail_status IN ('pending','processing','sent','failed')),
        mail_error TEXT NOT NULL DEFAULT '', mail_attempts INTEGER NOT NULL DEFAULT 0,
        mail_sent_at REAL, lease_until REAL NOT NULL DEFAULT 0, lease_token TEXT,
        UNIQUE(user_id,referred_user_id,snapshot_key))''')
    db.execute('CREATE INDEX IF NOT EXISTS rebate_request_mail ON rebate_requests(mail_status,lease_until)')
    columns = {row['name'] for row in db.execute('PRAGMA table_info(rebate_requests)')}
    if 'notification_kind' not in columns:
        db.execute("ALTER TABLE rebate_requests ADD COLUMN notification_kind TEXT NOT NULL DEFAULT 'new'")
    if 'wechat_id' not in columns:
        db.execute("ALTER TABLE rebate_requests ADD COLUMN wechat_id TEXT NOT NULL DEFAULT ''")
    if 'wechat_mobile' not in columns:
        db.execute("ALTER TABLE rebate_requests ADD COLUMN wechat_mobile TEXT NOT NULL DEFAULT ''")
    db.execute("UPDATE rebate_requests SET wechat_id=contact WHERE wechat_id='' AND contact_type='wechat'")
    db.execute("UPDATE rebate_requests SET wechat_mobile=contact WHERE wechat_mobile='' AND contact_type='phone'")


def _snapshot(db, uid, referred_uid):
    referred = db.execute('SELECT username FROM users WHERE id=? AND referrer_id=? AND is_admin=0',
                          (referred_uid, uid)).fetchone()
    if not referred:
        raise HTTPException(404, '邀请记录不存在')
    purchases = service_packages.purchases(db, referred_uid)
    items = [item for item in purchases['items'] if not item['redeemed']]
    amount = sum(item['rebate_fen'] for item in items)
    if amount <= 0:
        raise HTTPException(409, '当前没有可申请兑换的返利，请刷新邀请记录')
    details = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    key = hashlib.sha256(details.encode()).hexdigest()
    return referred['username'], items, amount, details, key


def _receipt(row):
    return {key: row[key] for key in ('id', 'amount_fen', 'contact_type', 'contact', 'created',
                                     'wechat_id', 'wechat_mobile', 'mail_status', 'mail_error', 'notification_kind')}


def preview(db, uid, referred_uid):
    name, items, amount, _, key = _snapshot(db, uid, referred_uid)
    previous = db.execute('SELECT * FROM rebate_requests WHERE user_id=? AND referred_user_id=? AND snapshot_key=?',
                          (uid, referred_uid, key)).fetchone()
    account = db.execute('SELECT wechat_id,wechat_mobile FROM users WHERE id=?', (uid,)).fetchone()
    return {'referred_username': name, 'amount_fen': amount, 'items': items,
            'wechat_id': account['wechat_id'], 'wechat_mobile': account['wechat_mobile'],
            'request': _receipt(previous) if previous else None}


def list_requests(db, actor, *, page, page_size, mail_status='', q=''):
    """Return paginated applications visible to the current administrator."""
    clauses, params = ['(? OR u.is_admin=0)'], [actor['is_superadmin']]
    if mail_status:
        clauses.append('r.mail_status=?')
        params.append(mail_status)
    if q:
        clauses.append('''(instr(lower(r.username),lower(?))>0 OR
            instr(lower(r.referred_username),lower(?))>0 OR instr(r.contact,?)>0 OR
            instr(r.wechat_id,?)>0 OR instr(r.wechat_mobile,?)>0 OR
            instr(lower(r.details),lower(?))>0)''')
        params.extend([q, q, q, q, q, q])
    where = ' AND '.join(clauses)
    total = db.execute(f'''SELECT COUNT(*) FROM rebate_requests r
        JOIN users u ON u.id=r.user_id WHERE {where}''', params).fetchone()[0]
    rows = db.execute(f'''SELECT r.* FROM rebate_requests r JOIN users u ON u.id=r.user_id
        WHERE {where} ORDER BY r.id DESC LIMIT ? OFFSET ?''',
        (*params, page_size, (page - 1) * page_size))
    items = []
    for row in rows:
        item = dict(row)
        item['details'] = json.loads(item['details'])
        items.append(item)
    return {'items': items, 'total': total, 'page': page, 'page_size': page_size,
            'email_configured': email_auth.settings()['enabled']}


def delete_request(db, request_id, actor):
    """Delete an application visible to the administrator unless SMTP owns its lease."""
    row = db.execute('''SELECT r.* FROM rebate_requests r JOIN users u ON u.id=r.user_id
        WHERE r.id=? AND (? OR u.is_admin=0)''', (request_id, actor['is_superadmin'])).fetchone()
    if not row:
        raise HTTPException(404, '返利请求不存在')
    if row['mail_status'] == 'processing' and row['lease_until'] > time.time():
        raise HTTPException(409, '邮件正在发送，请稍后刷新再删除')
    db.execute('DELETE FROM rebate_requests WHERE id=?', (request_id,))


def create(db, uid, referred_uid, contact_type, contact, wechat_id='', wechat_mobile=''):
    """Snapshot pending purchases atomically; duplicate submissions do not resend delivered mail."""
    wechat_id = wechat_id.strip() or (contact if contact_type == 'wechat' else '')
    wechat_mobile = wechat_mobile.strip() or (contact if contact_type == 'phone' else '')
    name, _, amount, details, key = _snapshot(db, uid, referred_uid)
    previous = db.execute('SELECT * FROM rebate_requests WHERE user_id=? AND referred_user_id=? AND snapshot_key=?',
                          (uid, referred_uid, key)).fetchone()
    config = load_config()
    settings = config['rebate_requests']
    now = time.time()
    if previous:
        if (previous['contact_type'] != contact_type or previous['contact'] != contact or
                previous['wechat_id'] != wechat_id or previous['wechat_mobile'] != wechat_mobile):
            now = time.time()
            if previous['mail_status'] == 'processing' and previous['lease_until'] > now:
                raise HTTPException(409, '申请通知正在发送，请稍后再更新联系方式')
            count = db.execute('SELECT COUNT(*) FROM rebate_requests WHERE user_id=? AND created>?',
                               (uid, now - 3600)).fetchone()[0]
            if count >= settings['max_per_hour']:
                raise HTTPException(429, '更新过于频繁，请稍后重试', headers={'Retry-After': '3600'})
            db.execute('''UPDATE rebate_requests SET contact_type=?,contact=?,wechat_id=?,wechat_mobile=?,created=?,queued_at=?,
                notification_email=?,message_id=?,notification_kind='contact_update',mail_status='pending',
                mail_error='',mail_attempts=0,mail_sent_at=NULL,lease_until=0,lease_token=NULL WHERE id=?''',
                (contact_type, contact, wechat_id, wechat_mobile, now, now, settings['notification_email'],
                 f'<rebate-request-{secrets.token_hex(24)}@scu.local>', previous['id']))
            from app.services.user_contacts import update_wechat
            update_wechat(db, uid, wechat_id, wechat_mobile, '返利请求', now)
            updated = db.execute('SELECT * FROM rebate_requests WHERE id=?', (previous['id'],)).fetchone()
            return _receipt(updated), False, True
        if previous['mail_status'] != 'failed':
            return _receipt(previous), False, False
        if previous['queued_at'] + settings['retry_seconds'] > now:
            raise HTTPException(429, '通知重试过于频繁，请稍后重试', headers={'Retry-After': str(settings['retry_seconds'])})
        db.execute("""UPDATE rebate_requests SET mail_status='pending',mail_error='',lease_until=0,
            lease_token=NULL,queued_at=? WHERE id=?""", (now, previous['id']))
        return _receipt(db.execute('SELECT * FROM rebate_requests WHERE id=?', (previous['id'],)).fetchone()), False, True
    count = db.execute('SELECT COUNT(*) FROM rebate_requests WHERE user_id=? AND created>?', (uid, now - 3600)).fetchone()[0]
    if count >= settings['max_per_hour']:
        raise HTTPException(429, '申请过于频繁，请稍后重试', headers={'Retry-After': '3600'})
    username = db.execute('SELECT username FROM users WHERE id=?', (uid,)).fetchone()[0]
    iid = db.execute('''INSERT INTO rebate_requests(user_id,referred_user_id,username,referred_username,
        snapshot_key,details,amount_fen,contact_type,contact,wechat_id,wechat_mobile,created,queued_at,notification_email,message_id)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (uid, referred_uid, username, name, key, details, amount,
        contact_type, contact, wechat_id, wechat_mobile, now, now, settings['notification_email'],
        f'<rebate-request-{secrets.token_hex(24)}@scu.local>')).lastrowid
    from app.services.user_contacts import update_wechat
    update_wechat(db, uid, wechat_id, wechat_mobile, '返利请求', now)
    return _receipt(db.execute('SELECT * FROM rebate_requests WHERE id=?', (iid,)).fetchone()), True, True


def _money(fen):
    return f'¥{fen // 100}.{fen % 100:02d}'


def _message(row):
    created = datetime.fromtimestamp(row['created'], ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S')
    lines = [f"申请人：{row['username']}（用户编号 {row['user_id']}）",
             f"微信号：{row['wechat_id'] or '未填写'}",
             f"微信手机号：{row['wechat_mobile'] or '未填写'}",
             f"被邀请用户：{row['referred_username']}（用户编号 {row['referred_user_id']}）",
             f"本次待兑换返利总金额：{_money(row['amount_fen'])}", '', '套餐返利明细：']
    for item in json.loads(row['details']):
        lines.append(f"- {item['package_name']}（购买记录 #{item['id']}）：购买金额 {_money(item['price_fen'])}，"
                     f"返利比例 {item['rebate_basis_points'] / 100:g}%，返利 {_money(item['rebate_fen'])}")
    lines.extend(['', f'申请时间：{created}（北京时间）', f"申请编号：{row['id']}",
                  '金额及套餐为申请时的待兑换记录快照，已兑换记录未计入。请核对后台当前记录，实际发放后再标记已兑换。申请不会自动转账或更改返利状态。'])
    return '\n'.join(lines)


def process_notification(iid):
    """Send outside database transactions while respecting online backup restoration."""
    from app.services import backup_maintenance
    if not backup_maintenance.enter_request():
        return
    try:
        _deliver_notification(iid)
    finally:
        backup_maintenance.leave_request()


def _deliver_notification(iid):
    lease = secrets.token_hex(16)
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('''SELECT * FROM rebate_requests WHERE id=? AND
            (mail_status='pending' OR (mail_status='processing' AND lease_until<=?))''', (iid, time.time())).fetchone()
        if not row:
            return
        duration = load_config()['email_auth']['timeout_seconds'] * 8 + 60
        db.execute("""UPDATE rebate_requests SET mail_status='processing',lease_token=?,lease_until=?,
            mail_attempts=mail_attempts+1 WHERE id=?""", (lease, time.time() + duration, iid))
    status, error = 'sent', ''
    try:
        subject = '知序 · 返利申请联系方式已更新' if row['notification_kind'] == 'contact_update' else '知序 · 用户申请返利兑换'
        message = _message(row)
        if row['notification_kind'] == 'contact_update':
            message = f"申请人更新了返利申请联系方式。\n\n{message}"
        email_auth.send_notification(recipient=row['notification_email'], subject=subject,
                                     message_id=row['message_id'], body=message)
    except Exception as failure:
        status = 'failed'
        error = '邮件发送未确认成功，申请已保存。请稍后点击重试通知，或联系管理员核对。'
        _logger.warning('Rebate request %s mail failed (%s)', iid, type(failure).__name__)
    with connect() as db:
        db.execute('''UPDATE rebate_requests SET mail_status=?,mail_error=?,mail_sent_at=?,
            lease_until=0,lease_token=NULL WHERE id=? AND lease_token=?''',
            (status, error, time.time() if status == 'sent' else None, iid, lease))


def process_pending(stop_event):
    """Recover committed and expired requests using the existing notification worker."""
    with connect() as db:
        ids = [row[0] for row in db.execute('''SELECT id FROM rebate_requests WHERE mail_status='pending'
            OR (mail_status='processing' AND lease_until<=?) ORDER BY id LIMIT 20''', (time.time(),))]
    for iid in ids:
        if stop_event.is_set():
            return
        process_notification(iid)
