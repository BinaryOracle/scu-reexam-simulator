"""Durable administrator request metadata; business payloads and credentials are never retained."""
from contextvars import ContextVar
from datetime import datetime, time as day_time, timedelta
import secrets
import sqlite3
import time
from zoneinfo import ZoneInfo

from app.config import load_config
from app.db import connect
from app.services.admin_access import MODULES
from app.services.admin_audit_actions import refine_legacy_label


REQUEST_META = ContextVar('admin_audit_request_meta', default=None)
MODULE_LABELS = {item['id']: item['label'] for item in MODULES} | {
    'administrators': '管理员管理', 'operation_logs': '操作日志',
    'authentication': '登录与退出', 'live': '直播课堂', 'management': '后台管理',
}
CATEGORY_LABELS = {'mutation': '内容与设置变更', 'sensitive': '敏感操作', 'read': '查看与查询',
                   'authentication': '登录与退出'}
OUTCOME_LABELS = {'success': '成功', 'failure': '失败', 'denied': '未获授权', 'pending': '待核实'}


def initialize(db):
    """Keep snapshots independent of mutable or deleted administrator accounts."""
    db.execute('''CREATE TABLE IF NOT EXISTS admin_operation_logs(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        request_id TEXT NOT NULL UNIQUE, created REAL NOT NULL,
        actor_id INTEGER NOT NULL, actor_username TEXT NOT NULL, actor_role TEXT NOT NULL,
        module TEXT NOT NULL, category TEXT NOT NULL, action TEXT NOT NULL,
        object_ref TEXT NOT NULL, method TEXT NOT NULL, route TEXT NOT NULL,
        source_ip TEXT NOT NULL, outcome TEXT NOT NULL DEFAULT 'pending',
        status_code INTEGER, duration_ms INTEGER NOT NULL DEFAULT 0)''')
    db.execute('CREATE INDEX IF NOT EXISTS admin_logs_by_time ON admin_operation_logs(created DESC,id DESC)')
    db.execute('CREATE INDEX IF NOT EXISTS admin_logs_by_actor ON admin_operation_logs(actor_id,created DESC,id DESC)')
    db.execute('CREATE INDEX IF NOT EXISTS admin_logs_by_module ON admin_operation_logs(module,created DESC,id DESC)')


def authenticated_actor(authorization):
    """Resolve only a current active administrator, without retaining the bearer token."""
    if not authorization.startswith('Bearer '):
        return None
    with connect() as db:
        row = db.execute('''SELECT u.id,u.username,u.is_superadmin FROM users u
            JOIN sessions s ON s.user_id=u.id WHERE s.token=? AND s.expires>?
            AND u.is_active=1 AND u.is_admin=1''', (authorization[7:], time.time())).fetchone()
        return dict(row) if row else None


def _insert(db, actor, operation):
    return db.execute('''INSERT INTO admin_operation_logs
        (request_id,created,actor_id,actor_username,actor_role,module,category,action,
         object_ref,method,route,source_ip) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''', (
        secrets.token_hex(16), time.time(), actor['id'], actor['username'],
        'superadmin' if actor['is_superadmin'] else 'admin', operation['module'],
        operation['category'], operation['action'], operation['object_ref'],
        operation['method'], operation['route'], operation.get('source_ip', ''),
    )).lastrowid


def begin(actor, operation):
    """Commit an initial record before the managed operation is allowed to execute."""
    with connect() as db:
        return _insert(db, actor, operation)


def finish(entry_id, status_code, duration_ms, *, interrupted=False):
    """A server or transport error leaves the business outcome explicitly unconfirmed."""
    outcome = ('pending' if interrupted or status_code >= 500 else
               'success' if status_code < 400 else
               'denied' if status_code in (401, 403) else 'failure')
    with connect() as db:
        db.execute('UPDATE admin_operation_logs SET outcome=?,status_code=?,duration_ms=? WHERE id=?',
                   (outcome, status_code, max(0, int(duration_ms)), entry_id))


def record_login(db, user_id):
    """Record an administrator login in the same transaction as session creation."""
    row = db.execute('SELECT id,username,is_admin,is_superadmin FROM users WHERE id=?', (user_id,)).fetchone()
    if not row or not row['is_admin']:
        return
    meta = REQUEST_META.get() or {}
    try:
        entry_id = _insert(db, row, {
            'module': 'authentication', 'category': 'authentication', 'action': '登录后台账号',
            'object_ref': '', 'method': 'POST', 'route': meta.get('route', '/api/login'),
            'source_ip': meta.get('source_ip', ''),
        })
        db.execute("UPDATE admin_operation_logs SET outcome='success',status_code=200 WHERE id=?", (entry_id,))
    except (sqlite3.Error, OSError) as error:
        from fastapi import HTTPException
        raise HTTPException(503, '操作日志暂时无法保存，本次登录未完成；请检查服务器存储后重试。') from error


def _view(row):
    value = dict(row)
    value['action'] = refine_legacy_label(value['action'], value['route'], value['method'])
    value.update(module_label=MODULE_LABELS.get(value['module'], '后台管理'),
                 category_label=CATEGORY_LABELS.get(value['category'], value['category']),
                 outcome_label=OUTCOME_LABELS[value['outcome']])
    return value


def describe_changed_fields(db, fields, labels, *, action):
    """Retain only approved field labels in the same transaction as the business change."""
    entry_id = (REQUEST_META.get() or {}).get('entry_id')
    descriptions = [label for field, label in labels.items() if field in fields]
    if entry_id and descriptions:
        db.execute('UPDATE admin_operation_logs SET action=? WHERE id=?',
                   (action + '：' + '、'.join(descriptions), entry_id))


def timezone():
    """Use the platform's configured training/reward timezone for calendar filters."""
    return ZoneInfo(load_config()['training']['timezone'])


def list_entries(db, *, actor_id=None, module=None, category='important', outcome=None,
                 start_date=None, end_date=None, page=1, page_size=20, snapshot_id=None):
    """Return a stable newest-first page; calendar end dates include the entire day."""
    current_entry = (REQUEST_META.get() or {}).get('entry_id')
    if snapshot_id is None:
        snapshot_id = (current_entry - 1 if current_entry else
                       db.execute('SELECT COALESCE(MAX(id),0) FROM admin_operation_logs').fetchone()[0])
    clauses, values = ['id<=?'], [snapshot_id]
    for field, value in (('actor_id', actor_id), ('module', module), ('outcome', outcome)):
        if value is not None:
            clauses.append(f'{field}=?')
            values.append(value)
    if category == 'important':
        clauses.append("category!='read'")
    elif category != 'all':
        clauses.append('category=?')
        values.append(category)
    if start_date:
        clauses.append('created>=?')
        values.append(datetime.combine(start_date, day_time.min, tzinfo=timezone()).timestamp())
    if end_date:
        clauses.append('created<?')
        values.append(datetime.combine(end_date + timedelta(days=1), day_time.min, tzinfo=timezone()).timestamp())
    where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
    total = db.execute('SELECT COUNT(*) FROM admin_operation_logs' + where, values).fetchone()[0]
    rows = db.execute('SELECT * FROM admin_operation_logs' + where +
                      ' ORDER BY created DESC,id DESC LIMIT ? OFFSET ?',
                      [*values, page_size, (page - 1) * page_size]).fetchall()
    return {'items': [_view(row) for row in rows], 'total': total, 'page': page, 'page_size': page_size,
            'timezone': str(timezone()), 'snapshot_id': snapshot_id}


def filters(db):
    """Keep historic names selectable after account deletion or renaming."""
    actors = {}
    for row in db.execute('SELECT DISTINCT actor_id,actor_username FROM admin_operation_logs ORDER BY actor_id,actor_username'):
        actors.setdefault(row['actor_id'], []).append(row['actor_username'])
    return {'actors': [{'id': uid, 'label': ' / '.join(names)} for uid, names in actors.items()],
            'modules': [{'id': key, 'label': label} for key, label in MODULE_LABELS.items()],
            'categories': [{'id': key, 'label': label} for key, label in CATEGORY_LABELS.items()],
            'outcomes': [{'id': key, 'label': label} for key, label in OUTCOME_LABELS.items()],
            'timezone': str(timezone())}


def entry(db, entry_id):
    row = db.execute('SELECT * FROM admin_operation_logs WHERE id=?', (entry_id,)).fetchone()
    return _view(row) if row else None


def _deletion_where(db, selection):
    current = (REQUEST_META.get() or {}).get('entry_id', 0)
    cutoff = selection.snapshot_id
    if cutoff is None:
        cutoff = current - 1 if current else db.execute('SELECT COALESCE(MAX(id),0) FROM admin_operation_logs').fetchone()[0]
    clauses, values = ['id<=?', 'id!=?'], [cutoff, current]
    if selection.mode == 'selected':
        clauses.append('id IN (' + ','.join('?' for _ in selection.entry_ids) + ')')
        values.extend(selection.entry_ids)
    else:
        clauses.extend(['created>=?', 'created<?'])
        values.extend([
            datetime.combine(selection.start_date, day_time.min, tzinfo=timezone()).timestamp(),
            datetime.combine(selection.end_date + timedelta(days=1), day_time.min, tzinfo=timezone()).timestamp(),
        ])
    return ' AND '.join(clauses), values, cutoff


def deletion_preview(db, selection):
    """Count a fixed record range without deleting; newly appended records are excluded."""
    where, values, cutoff = _deletion_where(db, selection)
    count = db.execute('SELECT COUNT(*) FROM admin_operation_logs WHERE ' + where, values).fetchone()[0]
    return {'count': count, 'snapshot_id': cutoff, 'timezone': str(timezone())}


def delete_entries(db, selection):
    """Delete atomically after count confirmation, retaining this cleanup operation's record."""
    from fastapi import HTTPException
    where, values, _ = _deletion_where(db, selection)
    count = db.execute('SELECT COUNT(*) FROM admin_operation_logs WHERE ' + where, values).fetchone()[0]
    if count != selection.expected_count:
        raise HTTPException(409, '待删除记录已变化，请重新查询并确认后再删除。')
    db.execute('DELETE FROM admin_operation_logs WHERE ' + where, values)
    reference = f'deleted_count={count}'
    if selection.mode == 'time':
        reference += f' · start_date={selection.start_date} · end_date={selection.end_date}'
    action = ('按时间范围删除操作日志' if selection.mode == 'time' else
              '删除单条操作日志' if len(selection.entry_ids) == 1 else '批量删除操作日志')
    db.execute('UPDATE admin_operation_logs SET action=?,object_ref=? WHERE id=?',
               (action, reference, (REQUEST_META.get() or {}).get('entry_id', 0)))
    return {'deleted_count': count}
