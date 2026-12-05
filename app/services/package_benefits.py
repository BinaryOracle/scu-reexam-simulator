"""Validated package benefits, atomic local grants, and durable external grant jobs."""
import json
import re
import time
from typing import Annotated, Literal
from urllib.parse import urlsplit
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator

MODULES = {'training': 'can_training', 'coding': 'can_coding', 'interview': 'can_interview', 'exam': 'can_exam'}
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
    contest_ids: list[Annotated[StrictInt, Field(gt=0)]] = Field(default_factory=list, max_length=500)
    feishu_resources: list[FeishuResource] = Field(default_factory=list, max_length=20)

    @field_validator('modules', 'course_ids', 'contest_ids')
    @classmethod
    def unique_values(cls, values):
        return list(dict.fromkeys(values))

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
    db.execute('''CREATE TABLE IF NOT EXISTS package_course_grants(
        purchase_id INTEGER NOT NULL,
        course_id INTEGER NOT NULL REFERENCES live_courses(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        access_start_date TEXT, access_end_date TEXT,
        PRIMARY KEY(purchase_id,course_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS package_course_user ON package_course_grants(user_id,course_id)')
    db.execute('''CREATE TABLE IF NOT EXISTS package_contest_grants(
        purchase_id INTEGER NOT NULL,
        contest_id INTEGER NOT NULL REFERENCES contests(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        PRIMARY KEY(purchase_id,contest_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS package_contest_user ON package_contest_grants(user_id,contest_id)')
    db.execute('''UPDATE package_benefit_grants SET status='granted',error='飞书组织邀请已发送，无需等待用户接受',
        lease_until=0,updated=? WHERE kind='feishu' AND status='pending' AND payload LIKE '%"invited_user_id"%' ''',
        (time.time(),))
    db.execute('''UPDATE package_benefit_grants SET status='failed',error='旧版文档授权流程已停用；如需邀请，请在套餐明细中使用手机号重新发送组织邀请',
        lease_until=0,updated=? WHERE kind='feishu' AND status IN ('pending','processing')''', (time.time(),))


def validate_courses(db, benefits, actor):
    """Allow packages to grant only courses managed by the registering administrator."""
    from app.services.live import manage
    for cid in benefits['course_ids']:
        course = db.execute('SELECT * FROM live_courses WHERE id=?', (cid,)).fetchone()
        if not course:
            raise HTTPException(422, f'课程 {cid} 不存在，请重新选择')
        if not manage(course, actor):
            raise HTTPException(403, '套餐只能配置当前管理员可管理的课程')
        if course['publication_status'] != 'published':
            raise HTTPException(422, f'课程「{course["title"]}」尚未发布，不能加入套餐')


def validate_contests(db, benefits):
    """Reject package access grants that refer to contests no longer in the catalog."""
    for cid in benefits['contest_ids']:
        if not db.execute('SELECT 1 FROM contests WHERE id=?', (cid,)).fetchone():
            raise HTTPException(422, f'比赛 {cid} 不存在，请重新选择')


def apply(db, purchase_id, uid, pid, benefits, recipient, actor):
    """Apply each user's package benefits once; a removed registration cannot earn again."""
    previous = db.execute('''SELECT id,benefit_source_id,benefits_snapshot FROM service_package_purchases
        WHERE user_id=? AND package_id=? AND id<>? ORDER BY id LIMIT 1''', (uid, pid, purchase_id)).fetchone()
    if previous:
        db.execute('UPDATE service_package_purchases SET benefits_snapshot=?,benefit_source_id=? WHERE id=?',
                   (previous['benefits_snapshot'], previous['benefit_source_id'], purchase_id))
        return
    validate_courses(db, benefits, actor)
    validate_contests(db, benefits)
    if benefits['feishu_resources'] and recipient is None:
        raise HTTPException(422, '该套餐需要发送飞书组织邀请，请填写用户的飞书手机号')
    snapshot = {**benefits, 'feishu_recipient': recipient}
    db.execute('UPDATE service_package_purchases SET benefits_snapshot=?,benefit_source_id=? WHERE id=?',
               (json.dumps(snapshot, ensure_ascii=False), purchase_id, purchase_id))

    def record(kind, target, payload, status='granted'):
        db.execute('''INSERT INTO package_benefit_grants(purchase_id,kind,target,payload,status,updated)
            VALUES (?,?,?,?,?,?)''', (purchase_id, kind, str(target), json.dumps(payload, ensure_ascii=False), status, time.time()))

    if benefits['modules']:
        # Materialize old combined grants before updating the independent switches.
        db.execute('''UPDATE users SET can_training=1,can_coding=1
            WHERE id=? AND can_practice=1 AND can_training=0 AND can_coding=0''', (uid,))
        for module in benefits['modules']:
            db.execute(f'UPDATE users SET {MODULES[module]}=1 WHERE id=?', (uid,))
        db.execute('UPDATE users SET can_practice=(can_training AND can_coding) WHERE id=?', (uid,))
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
    for cid in benefits['contest_ids']:
        db.execute('INSERT INTO package_contest_grants(purchase_id,contest_id,user_id) VALUES (?,?,?)',
                   (purchase_id, cid, uid))
    for index, resource in enumerate(benefits['feishu_resources']):
        record('feishu', index, {'resource': resource, 'recipient': recipient}, 'pending')


def details(db, uid, purchase_id):
    row = db.execute('SELECT * FROM service_package_purchases WHERE id=? AND user_id=?', (purchase_id, uid)).fetchone()
    if not row:
        raise HTTPException(404, '购买记录不存在')
    grants = [{**dict(grant), 'payload': json.loads(grant['payload'])} for grant in db.execute('''SELECT
                id,kind,target,payload,status,attempts,error,updated FROM package_benefit_grants
                WHERE purchase_id=? ORDER BY id''', (row['benefit_source_id'],))]
    grants.extend({'kind': 'contest', 'target': str(grant['contest_id']),
                   'payload': {'title': grant['title']}, 'status': 'granted', 'attempts': 0,
                   'error': '', 'updated': row['created']}
                  for grant in db.execute('''SELECT g.contest_id,c.title FROM package_contest_grants g
                      JOIN contests c ON c.id=g.contest_id WHERE g.purchase_id=? ORDER BY g.contest_id''',
                                          (row['benefit_source_id'],)))
    return {'benefits': json.loads(row['benefits_snapshot']), 'source_purchase_id': row['benefit_source_id'],
            'grants': grants}


def process_purchase(purchase_id):
    """Send one organization invitation for all Feishu resources in a package."""
    from app.db import connect
    from app.services import feishu_permissions
    from app.config import load_config
    lease = load_config()['feishu']['lease_seconds']
    with connect() as db:
        row = db.execute('SELECT benefit_source_id FROM service_package_purchases WHERE id=?', (purchase_id,)).fetchone()
        if not row:
            return
        source_id = row['benefit_source_id']
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            now = time.time()
            jobs = db.execute("SELECT id,payload,status,attempts FROM package_benefit_grants WHERE purchase_id=? AND kind='feishu'", (source_id,)).fetchall()
            eligible = [job for job in jobs if job['status'] in ('pending', 'failed')]
            if not eligible:
                return
            for job in eligible:
                db.execute("UPDATE package_benefit_grants SET status='processing',attempts=attempts+1,lease_until=?,updated=? WHERE id=?",
                           (now + lease, now, job['id']))
            payload = json.loads(eligible[0]['payload'])
            ids = [job['id'] for job in eligible]
        error = ''
        try:
            invitation = feishu_permissions.invite_user(payload['recipient'])
        except feishu_permissions.TransientGrantError as failure:
            error = str(failure)
            invitation = None
        except feishu_permissions.GrantError as failure:
            error = str(failure)
            invitation = None
        except Exception:
            error = '飞书组织邀请处理异常，请检查服务端配置后重试'
            invitation = None
        with connect() as db:
            now = time.time()
            for gid in ids:
                job = db.execute('SELECT payload FROM package_benefit_grants WHERE id=?', (gid,)).fetchone()
                job_payload = json.loads(job['payload'])
                if invitation:
                    job_payload['invitation_status'] = invitation['status']
                db.execute('''UPDATE package_benefit_grants SET status=?,error=?,payload=?,lease_until=0,updated=?
                    WHERE id=? AND status='processing' ''',
                    ('failed' if error else 'granted', error,
                     json.dumps(job_payload, ensure_ascii=False), now, gid))


def process_pending_invitations(limit=50):
    """Keep the old maintenance hook inert; invitations are never polled after sending."""
    return 0


def requeue_oauth_failed_grants():
    """Keep the OAuth callback compatible; organization invitations do not use user tokens."""
    return 0
