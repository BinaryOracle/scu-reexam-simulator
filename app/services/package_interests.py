"""Purchase enquiries and durable SMTP delivery, separate from paid package rights."""
import logging
import secrets
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from app.config import load_config
from app.db import connect
from app.services import email_auth
from app.services.announcements import render_markdown

_logger = logging.getLogger(__name__)
_stop = threading.Event()
_thread = None


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS package_interests(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        package_id INTEGER NOT NULL REFERENCES service_packages(id),
        package_name TEXT NOT NULL, price_fen INTEGER NOT NULL,
        contact_type TEXT NOT NULL CHECK(contact_type IN ('wechat','phone')),
        contact TEXT NOT NULL, created REAL NOT NULL,
        notification_kind TEXT NOT NULL DEFAULT 'new' CHECK(notification_kind IN ('new','contact_update')),
        notification_email TEXT NOT NULL, message_id TEXT NOT NULL UNIQUE,
        mail_status TEXT NOT NULL DEFAULT 'pending'
            CHECK(mail_status IN ('pending','processing','sent','failed')),
        mail_error TEXT NOT NULL DEFAULT '', mail_attempts INTEGER NOT NULL DEFAULT 0,
        mail_sent_at REAL, lease_until REAL NOT NULL DEFAULT 0, lease_token TEXT,
        UNIQUE(user_id,package_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS package_interest_mail ON package_interests(mail_status,lease_until)')
    columns = {row['name'] for row in db.execute('PRAGMA table_info(package_interests)')}
    if 'notification_kind' not in columns:
        db.execute("ALTER TABLE package_interests ADD COLUMN notification_kind TEXT NOT NULL DEFAULT 'new'")
    if 'wechat_id' not in columns:
        db.execute("ALTER TABLE package_interests ADD COLUMN wechat_id TEXT NOT NULL DEFAULT ''")
    if 'wechat_mobile' not in columns:
        db.execute("ALTER TABLE package_interests ADD COLUMN wechat_mobile TEXT NOT NULL DEFAULT ''")
    db.execute("UPDATE package_interests SET wechat_id=contact WHERE wechat_id='' AND contact_type='wechat'")
    db.execute("UPDATE package_interests SET wechat_mobile=contact WHERE wechat_mobile='' AND contact_type='phone'")


def public_catalog(db, uid):
    account = db.execute('SELECT feishu_mobile,wechat_contact,wechat_id,wechat_mobile FROM users WHERE id=?', (uid,)).fetchone()
    rows = db.execute('''SELECT p.id,p.name,p.price_fen,p.rebate_basis_points,p.description,i.id AS interest_id,
        i.contact_type,i.contact,i.wechat_id,i.wechat_mobile,i.created FROM service_packages p LEFT JOIN package_interests i
        ON i.package_id=p.id AND i.user_id=? WHERE p.enabled=1 ORDER BY p.id DESC''', (uid,))
    return [{'id': row['id'], 'name': row['name'], 'price_fen': row['price_fen'],
             'rebate_basis_points': row['rebate_basis_points'],
             'feishu_mobile': account['feishu_mobile'],
             'wechat_contact': account['wechat_contact'],
             'wechat_id': account['wechat_id'], 'wechat_mobile': account['wechat_mobile'],
             'description_html': render_markdown(row['description']),
             'interest': ({'id': row['interest_id'], 'contact_type': row['contact_type'],
                           'contact': row['contact'], 'wechat_id': row['wechat_id'],
                           'wechat_mobile': row['wechat_mobile'], 'created': row['created']} if row['interest_id'] else None)}
            for row in rows]


def create(db, uid, pid, contact_type, contact, feishu_mobile='', wechat_id='', wechat_mobile=''):
    """Snapshot one enquiry per user/package; callers hold an immediate transaction."""
    wechat_id = wechat_id.strip() or (contact if contact_type == 'wechat' else '')
    wechat_mobile = wechat_mobile.strip() or (contact if contact_type == 'phone' else '')
    previous = db.execute('SELECT * FROM package_interests WHERE user_id=? AND package_id=?', (uid, pid)).fetchone()
    if previous:
        now = time.time()
        account = db.execute('SELECT feishu_mobile FROM users WHERE id=?', (uid,)).fetchone()
        mobile_changed = bool(feishu_mobile and feishu_mobile != account['feishu_mobile'])
        contact_changed = (previous['contact_type'] != contact_type or previous['contact'] != contact
                           or previous['wechat_id'] != wechat_id or previous['wechat_mobile'] != wechat_mobile)
        changed = contact_changed or mobile_changed
        if changed:
            if previous['mail_status'] == 'processing' and previous['lease_until'] > now:
                raise HTTPException(409, '联系方式通知正在发送，请稍后再更新')
            settings = load_config()['package_interests']
            count = db.execute('SELECT COUNT(*) FROM package_interests WHERE user_id=? AND created>?',
                               (uid, now - 3600)).fetchone()[0]
            if count >= settings['max_per_hour']:
                raise HTTPException(429, '更新过于频繁，请稍后再试', headers={'Retry-After': '3600'})
            db.execute('''UPDATE package_interests SET contact_type=?,contact=?,wechat_id=?,wechat_mobile=?,created=?,notification_email=?,
                message_id=?,mail_status='pending',mail_error='',mail_attempts=0,mail_sent_at=NULL,
                lease_until=0,lease_token=NULL,notification_kind='contact_update' WHERE id=?''',
                (contact_type, contact, wechat_id, wechat_mobile, now, settings['notification_email'],
                 f'<package-interest-{secrets.token_hex(24)}@scu.local>', previous['id']))
        from app.services.user_contacts import update_wechat
        update_wechat(db, uid, wechat_id, wechat_mobile, '购买意向', now)
        db.execute('UPDATE users SET feishu_mobile=CASE WHEN ? != \'\' THEN ? ELSE feishu_mobile END WHERE id=?',
                   (feishu_mobile, feishu_mobile, uid))
        updated = db.execute('SELECT * FROM package_interests WHERE id=?', (previous['id'],)).fetchone()
        return _receipt(updated), False, changed
    package = db.execute('SELECT * FROM service_packages WHERE id=? AND enabled=1', (pid,)).fetchone()
    if not package:
        raise HTTPException(404, '套餐已下架或不存在，请刷新套餐列表')
    settings = load_config()['package_interests']
    now = time.time()
    count = db.execute('SELECT COUNT(*) FROM package_interests WHERE user_id=? AND created>?', (uid, now - 3600)).fetchone()[0]
    if count >= settings['max_per_hour']:
        raise HTTPException(429, '提交过于频繁，请稍后再试', headers={'Retry-After': '3600'})
    iid = db.execute('''INSERT INTO package_interests(user_id,package_id,package_name,price_fen,
        contact_type,contact,created,notification_email,message_id,wechat_id,wechat_mobile)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
        (uid, pid, package['name'], package['price_fen'], contact_type, contact, now,
         settings['notification_email'], f'<package-interest-{secrets.token_hex(24)}@scu.local>',
         wechat_id, wechat_mobile)).lastrowid
    from app.services.user_contacts import update_wechat
    update_wechat(db, uid, wechat_id, wechat_mobile, '购买意向', now)
    db.execute('UPDATE users SET feishu_mobile=CASE WHEN ? != \'\' THEN ? ELSE feishu_mobile END WHERE id=?',
               (feishu_mobile, feishu_mobile, uid))
    return _receipt(db.execute('SELECT * FROM package_interests WHERE id=?', (iid,)).fetchone()), True, True


def _receipt(row):
    return {key: row[key] for key in ('id', 'package_id', 'package_name', 'price_fen', 'contact_type',
        'contact', 'wechat_id', 'wechat_mobile', 'created')}


def list_interests(db, actor, *, page, page_size, package_id=None, mail_status='', q=''):
    clauses, params = ['(? OR u.is_admin=0)'], [actor['is_superadmin']]
    if package_id is not None:
        clauses.append('i.package_id=?'); params.append(package_id)
    if mail_status:
        clauses.append('i.mail_status=?'); params.append(mail_status)
    if q:
        clauses.append("(instr(lower(u.username),lower(?))>0 OR instr(i.contact,?)>0 OR instr(i.wechat_id,?)>0 OR instr(i.wechat_mobile,?)>0 OR instr(lower(i.package_name),lower(?))>0)")
        params.extend([q, q, q, q, q])
    where = ' AND '.join(clauses)
    total = db.execute(f'SELECT COUNT(*) FROM package_interests i JOIN users u ON u.id=i.user_id WHERE {where}', params).fetchone()[0]
    rows = db.execute(f'''SELECT i.id,i.user_id,u.username,i.package_id,i.package_name,i.price_fen,
        i.contact_type,i.contact,i.wechat_id,i.wechat_mobile,u.feishu_mobile,i.created,i.mail_status,i.mail_error,i.mail_attempts,i.mail_sent_at
        FROM package_interests i JOIN users u ON u.id=i.user_id WHERE {where}
        ORDER BY i.id DESC LIMIT ? OFFSET ?''', (*params, page_size, (page - 1) * page_size))
    return {'items': [dict(row) for row in rows], 'total': total, 'page': page, 'page_size': page_size,
            'email_configured': email_auth.settings()['enabled']}


def queue_retry(db, iid, actor):
    row = db.execute('''SELECT i.* FROM package_interests i JOIN users u ON u.id=i.user_id
        WHERE i.id=? AND (? OR u.is_admin=0)''', (iid, actor['is_superadmin'])).fetchone()
    if not row:
        raise HTTPException(404, '购买意向不存在')
    if row['mail_status'] == 'sent' or (row['mail_status'] == 'processing' and row['lease_until'] > time.time()):
        raise HTTPException(409, '通知已发送或正在发送，无需重复操作')
    db.execute("UPDATE package_interests SET mail_status='pending',mail_error='',lease_until=0,lease_token=NULL WHERE id=?", (iid,))


def delete_interest(db, iid, actor):
    """Delete a visible enquiry unless its notification is currently being sent."""
    row = db.execute('''SELECT i.* FROM package_interests i JOIN users u ON u.id=i.user_id
        WHERE i.id=? AND (? OR u.is_admin=0)''', (iid, actor['is_superadmin'])).fetchone()
    if not row:
        raise HTTPException(404, '购买意向不存在')
    if row['mail_status'] == 'processing' and row['lease_until'] > time.time():
        raise HTTPException(409, '邮件正在发送，请稍后刷新列表再删除')
    db.execute('DELETE FROM package_interests WHERE id=?', (iid,))


def process_notification(iid):
    """Keep background SMTP work out of online restore transactions."""
    from app.services import backup_maintenance
    if not backup_maintenance.enter_request():
        return
    try:
        _deliver_notification(iid)
    finally:
        backup_maintenance.leave_request()


def _deliver_notification(iid):
    """Claim before SMTP, send outside SQLite, and publish status only for this lease."""
    lease = secrets.token_hex(16)
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('''SELECT i.*,u.username,u.feishu_mobile FROM package_interests i JOIN users u ON u.id=i.user_id
            WHERE i.id=? AND (mail_status='pending' OR (mail_status='processing' AND lease_until<=?))''',
            (iid, time.time())).fetchone()
        if not row:
            return
        # SMTP may perform several timeout-bounded operations; leave time for all of them.
        duration = load_config()['email_auth']['timeout_seconds'] * 8 + 60
        db.execute("""UPDATE package_interests SET mail_status='processing',lease_token=?,lease_until=?,
            mail_attempts=mail_attempts+1 WHERE id=?""", (lease, time.time() + duration, iid))
    created = datetime.fromtimestamp(row['created'], ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S')
    status, error = 'sent', ''
    try:
        subject = '知序 · 套餐购买意向联系方式已更新' if row['notification_kind'] == 'contact_update' else '知序 · 新的套餐购买意向'
        action = '更新了购买意向中的联系方式' if row['notification_kind'] == 'contact_update' else '提交了购买意向'
        email_auth.send_notification(recipient=row['notification_email'], subject=subject,
            message_id=row['message_id'], body=(
                f"用户 {row['username']}（用户编号 {row['user_id']}）{action}。\n\n"
                f"套餐：{row['package_name']}\n价格：¥{row['price_fen'] // 100}.{row['price_fen'] % 100:02d}\n"
                f"微信号：{row['wechat_id'] or '未填写'}\n微信手机号：{row['wechat_mobile'] or '未填写'}\n"
                f"飞书手机号：{row['feishu_mobile']}\n"
                f"提交时间：{created}（北京时间）\n意向编号：{iid}\n\n"
                '请登录后台「套餐管理 → 购买意向」查看。此记录仅为购买意向，不代表付款或开通权益。'))
    except Exception as failure:
        status = 'failed'
        error = ('邮件服务尚未配置，请检查 email_auth 的 SMTP 配置后重试。' if isinstance(failure, HTTPException)
                 else '邮件发送未确认成功，请检查 SMTP 服务及收件邮箱，确认后重试。')
        # SMTP errors can contain contact data or secrets; retain only the exception class.
        _logger.warning('Package interest %s mail failed (%s)', iid, type(failure).__name__)
    with connect() as db:
        db.execute('''UPDATE package_interests SET mail_status=?,mail_error=?,mail_sent_at=?,
            lease_until=0,lease_token=NULL WHERE id=? AND lease_token=?''',
            (status, error, time.time() if status == 'sent' else None, iid, lease))


def process_pending():
    """Recover committed requests and expired delivery leases after restart."""
    with connect() as db:
        ids = [row[0] for row in db.execute('''SELECT id FROM package_interests WHERE mail_status='pending'
            OR (mail_status='processing' AND lease_until<=?) ORDER BY id LIMIT 20''', (time.time(),))]
    for iid in ids:
        if _stop.is_set():
            return
        process_notification(iid)
    from app.services import rebate_requests
    rebate_requests.process_pending(_stop)


def _run():
    while not _stop.is_set():
        try:
            process_pending()
        except Exception as error:
            _logger.warning('Package interest worker failed (%s); retrying next cycle', type(error).__name__)
        _stop.wait(load_config()['package_interests']['worker_interval_seconds'])


def start():
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_run, name='package-interest-mail', daemon=True)
    _thread.start()


def stop():
    _stop.set()
    if _thread:
        _thread.join(timeout=20)
