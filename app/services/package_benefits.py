"""Validated package benefits, atomic local grants, and durable external grant jobs."""
import json
import re
import logging
import threading
import time
from typing import Annotated, Literal
from urllib.parse import urlsplit
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator

_logger = logging.getLogger(__name__)
_stop = threading.Event()
_thread = None
RESOURCE_PATHS = {'drive/folder': 'folder', 'docx': 'docx', 'docs': 'doc', 'doc': 'doc',
                  'sheets': 'sheet', 'base': 'bitable', 'wiki': 'wiki', 'file': 'file', 'slides': 'slides'}
def resource_location(url):
    """Parse a supported Feishu resource without fetching a user-supplied URL."""
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or not parsed.hostname or
        not re.fullmatch(r'(?:[A-Za-z0-9-]+\.)*feishu\.cn', parsed.hostname) or
        parsed.username or parsed.password or parsed.port or parsed.query or parsed.fragment):
        raise ValueError('请输入不含密码和查询参数的飞书文档或目录 HTTPS 链接')
    match = re.fullmatch(r'/(drive/folder|docx|docs|doc|sheets|base|wiki|file|slides)/([A-Za-z0-9]+)/*', parsed.path)
    if not match:
        raise ValueError('暂不支持此飞书链接，请使用文档或文件夹的直接链接')
    return RESOURCE_PATHS[match[1]], match[2]


class FeishuResource(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: StrictStr = Field(default='', max_length=100)
    url: StrictStr = Field(max_length=500)
    permission: Literal['view', 'edit', 'full_access'] = 'view'

    @field_validator('url')
    @classmethod
    def resource_url(cls, value):
        parsed = urlsplit(value.strip())
        # The ordinary share-link source marker carries no permission or password.
        if parsed.query == 'from=from_copylink':
            value = parsed._replace(query='').geturl()
        resource_location(value.strip())
        return value.strip().rstrip('/')


class Benefits(BaseModel):
    model_config = ConfigDict(extra='forbid')
    modules: list[Literal['training', 'coding', 'interview', 'exam']] = Field(default_factory=list, max_length=4)
    gift_points: StrictInt = Field(default=0, ge=0, le=1000000)
    course_ids: list[Annotated[StrictInt, Field(gt=0)]] = Field(default_factory=list, max_length=500)
    feishu_chat_ids: list[StrictStr] = Field(default_factory=list, max_length=20)
    feishu_resources: list[FeishuResource] = Field(default_factory=list, max_length=20)

    @field_validator('modules', 'course_ids')
    @classmethod
    def unique_values(cls, values):
        return list(dict.fromkeys(values))

    @field_validator('feishu_chat_ids')
    @classmethod
    def unique_chat_ids(cls, values):
        normalized = [value.strip() for value in values]
        if any(not re.fullmatch(r'oc_[A-Za-z0-9_-]{1,200}', value) for value in normalized):
            raise ValueError('请选择有效的飞书群聊')
        return list(dict.fromkeys(normalized))

    @field_validator('feishu_resources')
    @classmethod
    def unique_resources(cls, values):
        locations = [resource_location(value.url) for value in values]
        if len(set(locations)) != len(locations):
            raise ValueError('同一飞书资源只能配置一次')
        return values


class FeishuRecipient(BaseModel):
    model_config = ConfigDict(extra='forbid')
    member_type: Literal['mobile']
    member_id: StrictStr = Field(min_length=1, max_length=254)
    name: StrictStr | None = Field(default=None, max_length=255)

    @field_validator('member_id')
    @classmethod
    def single_line(cls, value, info):
        value = value.strip()
        patterns = {'mobile': r'(?:1\d{10}|\+[1-9]\d{6,14})'}
        pattern = patterns.get(info.data.get('member_type'), r'(?!)')
        if not re.fullmatch(pattern, value):
            raise ValueError('请输入 11 位手机号或含国际区号的手机号')
        return value

    @field_validator('name')
    @classmethod
    def nonblank_name(cls, value):
        if value is None:
            return None
        value = value.strip()
        if not value or any(ord(char) < 32 for char in value):
            raise ValueError('飞书姓名不能为空或包含控制字符')
        return value

def initialize(db):
    for table, column, definition in (
        ('service_packages', 'benefits', "TEXT NOT NULL DEFAULT '{}'"),
        ('service_package_purchases', 'benefits_snapshot', 'TEXT'),
        ('service_package_purchases', 'benefit_source_id', 'INTEGER')):
        if column not in {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}:
            db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
    # Pre-feature purchases intentionally receive no retroactive gifts.
    db.execute("UPDATE service_package_purchases SET benefits_snapshot='{}',benefit_source_id=id WHERE benefits_snapshot IS NULL")
    db.execute('''CREATE TABLE IF NOT EXISTS package_benefit_grants(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        purchase_id INTEGER NOT NULL REFERENCES service_package_purchases(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK(kind IN ('modules','points','course','feishu')),
        target TEXT NOT NULL, payload TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('pending','processing','granted','failed')),
        attempts INTEGER NOT NULL DEFAULT 0, lease_until REAL NOT NULL DEFAULT 0,
        error TEXT NOT NULL DEFAULT '', updated REAL NOT NULL,
        UNIQUE(purchase_id,kind,target))''')
    db.execute('''CREATE TABLE IF NOT EXISTS package_gift_reversals(
        purchase_id INTEGER PRIMARY KEY REFERENCES service_package_purchases(id) ON DELETE CASCADE,
        points_removed INTEGER NOT NULL CHECK(points_removed>=0), created REAL NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS package_module_grants(
        purchase_id INTEGER NOT NULL REFERENCES service_package_purchases(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        module TEXT NOT NULL CHECK(module IN ('training','coding','interview','exam')),
        PRIMARY KEY(purchase_id,module))''')
    db.execute('CREATE INDEX IF NOT EXISTS package_modules_user ON package_module_grants(user_id,module)')
    db.execute('''CREATE TABLE IF NOT EXISTS package_benefit_removals(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        purchase_id INTEGER NOT NULL REFERENCES service_package_purchases(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK(kind IN ('chat','organization')),
        target TEXT NOT NULL, payload TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('pending','processing','granted','failed','skipped')),
        attempts INTEGER NOT NULL DEFAULT 0, lease_until REAL NOT NULL DEFAULT 0,
        dismissed INTEGER NOT NULL DEFAULT 0 CHECK(dismissed IN (0,1)),
        error TEXT NOT NULL DEFAULT '', updated REAL NOT NULL,
        UNIQUE(purchase_id,kind,target))''')
    removal_columns = {row['name'] for row in db.execute('PRAGMA table_info(package_benefit_removals)')}
    if 'dismissed' not in removal_columns:
        db.execute('ALTER TABLE package_benefit_removals ADD COLUMN dismissed INTEGER NOT NULL DEFAULT 0 CHECK(dismissed IN (0,1))')
    db.execute('''CREATE TABLE IF NOT EXISTS package_course_grants(
        purchase_id INTEGER NOT NULL,
        course_id INTEGER NOT NULL REFERENCES live_courses(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        access_start_date TEXT, access_end_date TEXT,
        PRIMARY KEY(purchase_id,course_id))''')
    db.execute('''CREATE TABLE IF NOT EXISTS package_feishu_checks(
        purchase_id INTEGER PRIMARY KEY REFERENCES service_package_purchases(id) ON DELETE CASCADE,
        checked REAL NOT NULL DEFAULT 0,lease_until REAL NOT NULL DEFAULT 0,error TEXT NOT NULL DEFAULT '')''')
    db.execute('CREATE INDEX IF NOT EXISTS package_course_user ON package_course_grants(user_id,course_id)')
    db.execute('''CREATE TABLE IF NOT EXISTS contest_service_packages(
        contest_id INTEGER NOT NULL REFERENCES contests(id) ON DELETE CASCADE,
        package_id INTEGER NOT NULL REFERENCES service_packages(id) ON DELETE CASCADE,
        PRIMARY KEY(contest_id,package_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS contest_packages_by_package ON contest_service_packages(package_id,contest_id)')
    package_grants = {row['name'] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'package_contest_grants' in package_grants:
        db.execute('''INSERT OR IGNORE INTO contest_service_packages(contest_id,package_id)
            SELECT DISTINCT g.contest_id,p.package_id FROM package_contest_grants g
            JOIN service_package_purchases p ON p.id=g.purchase_id
            WHERE EXISTS (SELECT 1 FROM contests c WHERE c.id=g.contest_id)''')
        db.execute('DROP TABLE package_contest_grants')
    for row in db.execute('SELECT id,benefits FROM service_packages').fetchall():
        benefits = json.loads(row['benefits'] or '{}')
        if 'contest_ids' in benefits:
            for contest_id in benefits['contest_ids']:
                db.execute('''INSERT OR IGNORE INTO contest_service_packages(contest_id,package_id)
                    SELECT id,? FROM contests WHERE id=?''', (row['id'], contest_id))
            benefits.pop('contest_ids')
            db.execute('UPDATE service_packages SET benefits=? WHERE id=?',
                       (json.dumps(benefits, ensure_ascii=False), row['id']))
    db.execute('''UPDATE package_benefit_grants SET status='granted',error='飞书组织邀请已发送，无需等待用户接受',
        lease_until=0,updated=? WHERE kind='feishu' AND status='pending' AND payload LIKE '%"resource"%'
        AND payload LIKE '%"invited_user_id"%' ''',
        (time.time(),))
    db.execute('''UPDATE package_benefit_grants SET status='failed',error='旧版文档授权流程已停用；如需邀请，请在套餐明细中使用手机号重新发送组织邀请',
        lease_until=0,updated=? WHERE kind='feishu' AND status IN ('pending','processing')
        AND payload LIKE '%"resource"%' ''', (time.time(),))


def validate_courses(db, benefits, actor):
    """Require a module grant before registering published course benefits."""
    from app.services.admin_access import has_permission
    for cid in benefits['course_ids']:
        course = db.execute('SELECT * FROM live_courses WHERE id=?', (cid,)).fetchone()
        if not course:
            raise HTTPException(422, f'课程 {cid} 不存在，请重新选择')
        if not any(has_permission(actor, permission) for permission in ('packages', 'users')):
            raise HTTPException(403, '套餐只能配置当前管理员可管理的课程')
        if course['publication_status'] != 'published':
            raise HTTPException(422, f'课程「{course["title"]}」尚未发布，不能加入套餐')


def apply(db, purchase_id, uid, pid, benefits, recipient, actor):
    """Record benefits against this purchase so removal and later repurchases stay independent."""
    previous = db.execute('''SELECT benefits_snapshot FROM service_package_purchases
        WHERE user_id=? AND package_id=? AND id<>? ORDER BY id DESC LIMIT 1''', (uid, pid, purchase_id)).fetchone()
    if recipient is None and previous:
        recipient = json.loads(previous['benefits_snapshot'] or '{}').get('feishu_recipient')
    validate_courses(db, benefits, actor)
    if (benefits['feishu_resources'] or benefits['feishu_chat_ids']) and recipient is None:
        raise HTTPException(422, '该套餐需要发送飞书组织邀请，请填写用户的飞书手机号')
    snapshot = {**benefits, 'feishu_recipient': recipient}
    db.execute('UPDATE service_package_purchases SET benefits_snapshot=?,benefit_source_id=? WHERE id=?',
               (json.dumps(snapshot, ensure_ascii=False), purchase_id, purchase_id))

    def record(kind, target, payload, status='granted'):
        db.execute('''INSERT INTO package_benefit_grants(purchase_id,kind,target,payload,status,updated)
            VALUES (?,?,?,?,?,?)''', (purchase_id, kind, str(target), json.dumps(payload, ensure_ascii=False), status, time.time()))

    if benefits['modules']:
        for module in benefits['modules']:
            db.execute('INSERT INTO package_module_grants(purchase_id,user_id,module) VALUES (?,?,?)',
                       (purchase_id, uid, module))
        record('modules', 'access', benefits['modules'])
    if benefits['gift_points']:
        from app.services.points import adjust
        adjust(db, uid, benefits['gift_points'], kind='package_gift', reference=str(purchase_id))
        record('points', 'wallet', benefits['gift_points'])
    for cid in benefits['course_ids']:
        course = db.execute('SELECT * FROM live_courses WHERE id=?', (cid,)).fetchone()
        start, end = (course['points_access_start_date'], course['points_access_end_date']) if course['access_mode'] == 'points' else (None, None)
        if course['access_mode'] == 'points' and (not start or not end):
            raise HTTPException(409, f'课程「{course["title"]}」未设置访问起止日期')
        db.execute('''INSERT INTO package_course_grants(purchase_id,course_id,user_id,access_start_date,access_end_date)
            VALUES (?,?,?,?,?)''', (purchase_id, cid, uid, start, end))
        db.execute('DELETE FROM course_library_hidden WHERE course_id=? AND user_id=?', (cid, uid))
        record('course', cid, {'title': course['title'], 'access_start_date': start, 'access_end_date': end})
    for index, resource in enumerate(benefits['feishu_resources']):
        record('feishu', index, {'resource': resource, 'recipient': recipient}, 'pending')
    for chat_id in benefits['feishu_chat_ids']:
        record('feishu', chat_id, {'chat_id': chat_id, 'recipient': recipient}, 'pending')


def revoke_gift_points(db, uid, purchase_id):
    """Revoke a package's one-time point gift, capped at the user's current balance."""
    grant = db.execute("""SELECT payload FROM package_benefit_grants
        WHERE purchase_id=? AND kind='points' AND target='wallet'""", (purchase_id,)).fetchone()
    if not grant or db.execute('SELECT 1 FROM package_gift_reversals WHERE purchase_id=?', (purchase_id,)).fetchone():
        return
    granted = int(json.loads(grant['payload']))
    current = db.execute('SELECT points FROM users WHERE id=?', (uid,)).fetchone()
    if current is None:
        return
    removed = min(current['points'], granted)
    if removed:
        from app.services.points import adjust
        adjust(db, uid, -removed, kind='package_gift_reversal', reference=str(purchase_id))
    db.execute('INSERT INTO package_gift_reversals(purchase_id,points_removed,created) VALUES (?,?,?)',
               (purchase_id, removed, time.time()))


def queue_removals(db, uid, purchase_id, source_id):
    """Queue external removals only when no active package still needs the same access."""
    purchase = db.execute('''SELECT id,package_id,benefits_snapshot FROM service_package_purchases
        WHERE id=? AND user_id=?''', (purchase_id, uid)).fetchone()
    if not purchase:
        return
    benefits = json.loads(purchase['benefits_snapshot'] or '{}')
    grants = db.execute("""SELECT payload FROM package_benefit_grants
        WHERE purchase_id=? AND kind='feishu'""", (source_id,)).fetchall()
    chat_grants = {item['chat_id']: item for row in grants
                   if (item := json.loads(row['payload'])).get('chat_id')}
    now = time.time()
    for chat_id, grant in chat_grants.items():
        if db.execute('''SELECT 1 FROM service_package_purchases p
            WHERE p.user_id=? AND p.id<>? AND p.removed IS NULL
            AND EXISTS (SELECT 1 FROM json_each(p.benefits_snapshot,'$.feishu_chat_ids') j WHERE j.value=?) LIMIT 1''',
            (uid, purchase_id, chat_id)).fetchone():
            continue
        user_id = grant.get('invited_user_id')
        if user_id:
            db.execute('''INSERT OR IGNORE INTO package_benefit_removals
                (purchase_id,user_id,kind,target,payload,status,updated)
                VALUES (?,?,'chat',?,?,'pending',?)''',
                (purchase_id, uid, chat_id, json.dumps({'user_id': user_id}), now))
    if benefits.get('feishu_chat_ids') or benefits.get('feishu_resources'):
        still_needs_org = db.execute('''SELECT 1 FROM service_package_purchases p
            WHERE p.user_id=? AND p.id<>? AND p.removed IS NULL AND (
                json_array_length(p.benefits_snapshot,'$.feishu_chat_ids')>0 OR
                json_array_length(p.benefits_snapshot,'$.feishu_resources')>0) LIMIT 1''', (uid, purchase_id)).fetchone()
        if not still_needs_org:
            user_id = next((grant.get('invited_user_id') for grant in chat_grants.values()
                            if grant.get('invited_user_id')), None)
            if user_id:
                db.execute('''INSERT OR IGNORE INTO package_benefit_removals
                    (purchase_id,user_id,kind,target,payload,status,updated)
                    VALUES (?,?,'organization',?,?, 'pending',?)''',
                    (purchase_id, uid, user_id, json.dumps({'user_id': user_id}), now))


def process_pending_removals(limit=100):
    """Retry queued Feishu group and organization removals with durable leases."""
    from app.db import connect
    from app.services import feishu_permissions
    now = time.time()
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        removed = db.execute('''SELECT p.id,p.user_id,p.benefit_source_id FROM service_package_purchases p
            WHERE p.removed IS NOT NULL AND p.benefits_snapshot IS NOT NULL
            AND (json_array_length(p.benefits_snapshot,'$.feishu_chat_ids')>0 OR
                 json_array_length(p.benefits_snapshot,'$.feishu_resources')>0)
            AND NOT EXISTS (SELECT 1 FROM service_package_purchases active
                WHERE active.user_id=p.user_id AND active.benefit_source_id=p.benefit_source_id
                AND active.removed IS NULL)
            ORDER BY p.removed DESC LIMIT ?''', (limit,)).fetchall()
        for purchase in removed:
            queue_removals(db, purchase['user_id'], purchase['id'], purchase['benefit_source_id'] or purchase['id'])
        jobs = db.execute("""SELECT id,user_id,kind,target,payload FROM package_benefit_removals
            WHERE status='pending' OR (status='processing' AND lease_until<=?)
            ORDER BY id LIMIT ?""", (now, limit)).fetchall()
        for job in jobs:
            db.execute("""UPDATE package_benefit_removals SET status='processing',attempts=attempts+1,
                lease_until=?,updated=? WHERE id=?""", (now+300, now, job['id']))
    for job in jobs:
        payload = json.loads(job['payload'])
        with connect() as db:
            if job['kind'] == 'chat':
                still_required = db.execute('''SELECT 1 FROM service_package_purchases p
                    WHERE p.user_id=? AND p.removed IS NULL
                    AND EXISTS (SELECT 1 FROM json_each(p.benefits_snapshot,'$.feishu_chat_ids') j WHERE j.value=?) LIMIT 1''',
                    (job['user_id'], job['target'])).fetchone()
            else:
                still_required = db.execute('''SELECT 1 FROM service_package_purchases p
                    WHERE p.user_id=? AND p.removed IS NULL
                    AND (json_array_length(p.benefits_snapshot,'$.feishu_chat_ids')>0 OR
                         json_array_length(p.benefits_snapshot,'$.feishu_resources')>0) LIMIT 1''',
                    (job['user_id'],)).fetchone()
            if still_required:
                db.execute('''UPDATE package_benefit_removals SET status='skipped',error='仍有有效套餐依赖此飞书访问，已保留用户成员身份',
                    lease_until=0,updated=? WHERE id=? AND status='processing' ''', (time.time(), job['id']))
                continue
        try:
            if job['kind'] == 'chat':
                feishu_permissions.remove_chat_member(job['target'], payload['user_id'])
            else:
                feishu_permissions.remove_tenant_user(payload['user_id'])
        except feishu_permissions.TransientGrantError as failure:
            status, error = 'pending', str(failure)
        except feishu_permissions.GrantError as failure:
            status, error = 'failed', str(failure)
        except Exception as failure:
            status, error = 'failed', '飞书移除处理异常，请检查服务端配置后重试'
            _logger.warning('Feishu package removal %s failed (%s)', job['id'], type(failure).__name__)
        else:
            status, error = 'granted', ''
        with connect() as db:
            db.execute('''UPDATE package_benefit_removals SET status=?,error=?,lease_until=0,updated=?
                WHERE id=? AND status='processing' ''', (status, error, time.time(), job['id']))
    return len(jobs)


def details(db, uid, purchase_id):
    row = db.execute('SELECT * FROM service_package_purchases WHERE id=? AND user_id=?', (purchase_id, uid)).fetchone()
    if not row:
        raise HTTPException(404, '购买记录不存在')
    grants = [{**dict(grant), 'payload': json.loads(grant['payload'])} for grant in db.execute('''SELECT
                id,kind,target,payload,status,attempts,error,updated FROM package_benefit_grants
                WHERE purchase_id=? ORDER BY id''', (row['benefit_source_id'],))]
    package = db.execute('SELECT benefits,enabled FROM service_packages WHERE id=?', (row['package_id'],)).fetchone()
    configured = json.loads(package['benefits']).get('feishu_chat_ids', []) if package else []
    recorded = {grant['payload'].get('chat_id') for grant in grants if grant['kind'] == 'feishu'}
    removals = [{**dict(job), 'payload': json.loads(job['payload'])} for job in db.execute('''SELECT
        id,kind,target,payload,status,attempts,error,updated FROM package_benefit_removals
        WHERE purchase_id=? ORDER BY id''', (row['id'],))]
    return {'benefits': json.loads(row['benefits_snapshot']), 'source_purchase_id': row['benefit_source_id'],
            'grants': grants, 'removals': removals, 'feishu': {
                'configured_chat_ids': configured,
                'missing_chat_ids': [chat for chat in configured if chat not in recorded],
                'configuration_required': not configured and any(
                    grant['kind'] == 'feishu' and 'resource' in grant['payload'] for grant in grants),
                'check_error': (db.execute('SELECT error FROM package_feishu_checks WHERE purchase_id=?',
                    (row['benefit_source_id'],)).fetchone() or {'error': ''})['error'],
            }}


def sync_feishu_chats(db, uid, purchase_id):
    """Add missing current chat grants without replaying purchase rewards.

    The caller owns an immediate transaction. Re-registered purchases share their
    original grant source; existing chat jobs and their processing leases are preserved.
    """
    result = details(db, uid, purchase_id)
    active = db.execute('''SELECT 1 FROM service_package_purchases p JOIN service_packages s ON s.id=p.package_id
        WHERE p.id=? AND p.user_id=? AND p.removed IS NULL AND s.enabled=1''', (purchase_id, uid)).fetchone()
    if not active or not result['feishu']['configured_chat_ids']:
        raise HTTPException(409, '请先在启用的套餐中选择飞书群聊；已移除的购买记录不再自动入群')
    recipient = result['benefits'].get('feishu_recipient') or next((
        grant['payload'].get('recipient') for grant in result['grants'] if grant['kind'] == 'feishu'
        and grant['payload'].get('recipient')), None)
    if not recipient:
        mobile = db.execute('SELECT feishu_mobile FROM users WHERE id=?', (uid,)).fetchone()['feishu_mobile']
        recipient = {'member_type': 'mobile', 'member_id': mobile}
    try:
        recipient = FeishuRecipient.model_validate(recipient).model_dump(exclude_none=True)
    except ValueError:
        raise HTTPException(422, '购买记录没有有效的飞书手机号，请先完善用户的飞书手机号') from None
    for chat in result['feishu']['missing_chat_ids']:
        db.execute('''INSERT OR IGNORE INTO package_benefit_grants
            (purchase_id,kind,target,payload,status,updated) VALUES (?,'feishu',?,?,'pending',?)''',
            (result['source_purchase_id'], chat,
             json.dumps({'chat_id': chat, 'recipient': recipient}, ensure_ascii=False), time.time()))
    return len(result['feishu']['missing_chat_ids'])


def process_purchase(purchase_id, *, reconcile_chat_ids=None):
    """Invite a purchaser to the selected Feishu chats after organization membership is active."""
    from app.db import connect
    from app.services import feishu_permissions
    from app.config import load_config
    lease = load_config()['feishu']['lease_seconds']
    with connect() as db:
        row = db.execute('''SELECT p.benefit_source_id,s.benefits FROM service_package_purchases p
            JOIN service_packages s ON s.id=p.package_id JOIN users u ON u.id=p.user_id
            WHERE p.id=? AND p.removed IS NULL AND s.enabled=1 AND u.is_active=1''', (purchase_id,)).fetchone()
        if not row:
            return
        source_id = row['benefit_source_id']
        current_chats = set(json.loads(row['benefits']).get('feishu_chat_ids', []))
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            now = time.time()
            jobs = db.execute("SELECT id,payload,status,attempts,lease_until FROM package_benefit_grants WHERE purchase_id=? AND kind='feishu'", (source_id,)).fetchall()
            eligible = [job for job in jobs if (
                'chat_id' not in json.loads(job['payload']) or json.loads(job['payload'])['chat_id'] in current_chats) and (
                reconcile_chat_ids is None or json.loads(job['payload']).get('chat_id') in reconcile_chat_ids) and (
                job['status'] in ('pending', 'failed') or
                (job['status'] == 'granted' and reconcile_chat_ids is not None) or
                (job['status'] == 'processing' and job['lease_until'] <= now))]
            if not eligible:
                return
            for job in eligible:
                db.execute("UPDATE package_benefit_grants SET status='processing',attempts=attempts+1,lease_until=?,updated=? WHERE id=?",
                           (now + lease, now, job['id']))
            legacy_jobs = [job for job in eligible if 'resource' in json.loads(job['payload'])]
            chat_jobs = [job for job in eligible if 'chat_id' in json.loads(job['payload'])]
        if legacy_jobs:
            _process_legacy_feishu_grants(legacy_jobs, feishu_permissions, connect)
        if chat_jobs:
            _process_feishu_chat_grants(chat_jobs, feishu_permissions, connect)


def _save_feishu_grant(connect, job, status, error='', payload=None):
    payload = payload if payload is not None else json.loads(job['payload'])
    with connect() as db:
        db.execute('''UPDATE package_benefit_grants SET status=?,error=?,payload=?,lease_until=0,updated=?
            WHERE id=? AND status='processing' AND attempts=? ''',
            (status, error, json.dumps(payload, ensure_ascii=False), time.time(), job['id'], job['attempts']+1))


def _process_legacy_feishu_grants(jobs, feishu_permissions, connect):
    """Keep already configured document grants on their previous organization-invite behavior."""
    try:
        invitation = feishu_permissions.invite_user(json.loads(jobs[0]['payload'])['recipient'])
    except feishu_permissions.TransientGrantError as failure:
        status, error, invitation = 'failed', str(failure), None
    except feishu_permissions.GrantError as failure:
        status, error, invitation = 'failed', str(failure), None
    except Exception:
        status, error, invitation = 'failed', '飞书组织邀请处理异常，请检查服务端配置后重试', None
    else:
        status, error = 'granted', ''
    for job in jobs:
        payload = json.loads(job['payload'])
        if invitation:
            payload['invitation_status'] = invitation['status']
        _save_feishu_grant(connect, job, status, error, payload)


def _process_feishu_chat_grants(jobs, feishu_permissions, connect):
    """Wait for organization acceptance before adding a member to the selected chats."""
    payloads = {job['id']: json.loads(job['payload']) for job in jobs}
    first = payloads[jobs[0]['id']]
    user_id = first.get('invited_user_id')
    invitation_status = first.get('invitation_status', '')
    try:
        if not user_id:
            invitation = feishu_permissions.invite_user(first['recipient'])
            user_id = invitation.get('user_id')
            invitation_status = invitation.get('status', '')
        if not isinstance(user_id, str) or not user_id:
            raise feishu_permissions.GrantError('飞书组织邀请没有返回成员标识，请稍后重试')
        feishu_permissions._require_active_member(user_id)
    except feishu_permissions.PendingAcceptance as failure:
        for job in jobs:
            payload = payloads[job['id']]
            payload['invited_user_id'] = failure.user_id
            payload['invitation_status'] = invitation_status or 'invited'
            _save_feishu_grant(connect, job, 'pending', '组织邀请已发送，等待用户接受；加入组织后会自动进入所选群聊', payload)
        return
    except feishu_permissions.TransientGrantError as failure:
        for job in jobs:
            _save_feishu_grant(connect, job, 'pending', str(failure), payloads[job['id']])
        return
    except feishu_permissions.GrantError as failure:
        for job in jobs:
            _save_feishu_grant(connect, job, 'failed', str(failure), payloads[job['id']])
        return
    except Exception:
        for job in jobs:
            _save_feishu_grant(connect, job, 'failed', '飞书群聊授权处理异常，请检查服务端配置后重试', payloads[job['id']])
        return
    for job in jobs:
        payload = payloads[job['id']]
        payload.update(invited_user_id=user_id, invitation_status=invitation_status, organization_active=True)
        payload.pop('chat_status', None)
        try:
            if not feishu_permissions.is_chat_member(payload['chat_id'], user_id):
                feishu_permissions.add_chat_member(payload['chat_id'], user_id)
                if not feishu_permissions.is_chat_member(payload['chat_id'], user_id):
                    raise feishu_permissions.TransientGrantError('添加请求已提交，正在核实实际入群状态；系统将自动继续检查')
        except feishu_permissions.TransientGrantError as failure:
            _save_feishu_grant(connect, job, 'pending', str(failure), payload)
        except feishu_permissions.GrantError as failure:
            _save_feishu_grant(connect, job, 'failed', str(failure), payload)
        except Exception:
            _save_feishu_grant(connect, job, 'failed', '添加飞书群成员失败，请检查机器人群权限后重试', payload)
        else:
            payload['chat_status'] = 'added'
            _save_feishu_grant(connect, job, 'granted', '', payload)


def process_pending_invitations(limit=50):
    """Reconcile active purchasers against current package chats once per minute.

    Completed and failed jobs are checked again against real membership. Removed
    purchases and delisted packages are excluded; local reward snapshots stay intact.
    """
    from app.db import connect
    now = time.time()
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        purchases = db.execute("""SELECT p.id,p.user_id,p.benefit_source_id FROM service_package_purchases p
            JOIN service_packages s ON s.id=p.package_id
            LEFT JOIN package_feishu_checks c ON c.purchase_id=p.benefit_source_id
            JOIN users u ON u.id=p.user_id
            WHERE p.removed IS NULL AND s.enabled=1 AND u.is_active=1
            AND (json_array_length(s.benefits,'$.feishu_chat_ids')>0
                 OR json_array_length(s.benefits,'$.feishu_resources')>0)
            AND COALESCE(c.checked,0)<=? AND COALESCE(c.lease_until,0)<=?
            ORDER BY COALESCE(c.checked,0),p.id LIMIT ?""", (now-60, now, limit)).fetchall()
        for row in purchases:
            db.execute("""INSERT INTO package_feishu_checks(purchase_id,checked,lease_until,error)
                VALUES (?,0,?,'') ON CONFLICT(purchase_id) DO UPDATE SET lease_until=excluded.lease_until""",
                (row['benefit_source_id'], now+300))
    for row in purchases:
        error = ''
        try:
            with connect() as db:
                db.execute('BEGIN IMMEDIATE')
                sync_feishu_chats(db, row['user_id'], row['id'])
                chats = details(db, row['user_id'], row['id'])['feishu']['configured_chat_ids']
            process_purchase(row['id'], reconcile_chat_ids=set(chats))
        except HTTPException as failure:
            error = str(failure.detail)
        except Exception as failure:
            error = '飞书成员核查异常，系统将在下一轮重试'
            _logger.warning('Feishu purchase %s reconciliation failed (%s)', row['id'], type(failure).__name__)
        finally:
            with connect() as db:
                db.execute('''UPDATE package_feishu_checks SET checked=?,lease_until=0,error=?
                    WHERE purchase_id=? AND lease_until=?''',
                    (time.time(), error, row['benefit_source_id'], now+300))
    return len(purchases)


def _run():
    while not _stop.is_set():
        try:
            process_pending_invitations()
            process_pending_removals()
        except Exception as error:
            _logger.warning('Feishu chat invitations could not be checked (%s)', type(error).__name__)
        _stop.wait(60)


def start():
    """Poll pending organization invitations while the application is running."""
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_run, name='feishu-chat-invitations', daemon=True)
    _thread.start()


def stop():
    """Stop the invitation poller during application shutdown."""
    _stop.set()
    if _thread:
        _thread.join(timeout=20)


def requeue_oauth_failed_grants():
    """Keep the OAuth callback compatible; organization invitations do not use user tokens."""
    return 0
