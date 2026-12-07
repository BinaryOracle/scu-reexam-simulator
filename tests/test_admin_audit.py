"""Root-only audit history covers management actions without retaining secrets."""
import json
import asyncio

import pytest
from test_system import client, login


ENDPOINT = '/api/admin/operation-logs'


def root(client):
    response = client.post('/api/login', json={'username': 'root', 'password': 'root'})
    assert response.status_code == 200
    return {'Authorization': 'Bearer ' + response.json()['token']}


def logs(client, actor, **params):
    response = client.get(ENDPOINT, headers=actor, params={'category': 'all', **params})
    assert response.status_code == 200, response.text
    return response.json()


def test_only_root_can_read_list_filters_and_details(client):
    owner = root(client)
    result = logs(client, owner)
    assert result['items'] and result['page_size'] == 20
    entry_id = result['items'][0]['id']
    assert client.get(f'{ENDPOINT}/{entry_id}', headers=owner).status_code == 200
    assert client.get(f'{ENDPOINT}/filters', headers=owner).status_code == 200
    for actor, expected in [(login(client, 'manager'), 403), (login(client, 'alice'), 403), ({}, 401)]:
        for suffix in ('', '/filters', f'/{entry_id}'):
            assert client.get(ENDPOINT + suffix, headers=actor).status_code == expected


def test_password_export_and_failed_operations_are_logged_without_secret_values(client):
    owner, manager = root(client), login(client, 'manager')
    secret = 'secret-body-never-store'
    created = client.post('/api/admin/users', headers=manager, json={'username': 'audited-student', 'password': secret})
    assert created.status_code == 201, created.text
    uid = created.json()['id']
    response = client.post(f'/api/admin/users/{uid}/reveal-password', headers=manager)
    assert response.status_code == 200 and response.json()['password'] == secret
    assert client.post('/api/admin/users', headers=manager, json={'username': 'invalid'}).status_code == 422
    entries = logs(client, owner, actor_id=2)['items']
    assert any(row['action'] == '查看用户密码' and row['category'] == 'sensitive' for row in entries)
    assert any(row['method'] == 'POST' and row['status_code'] == 201 and row['outcome'] == 'success' for row in entries)
    assert any(row['status_code'] == 422 and row['outcome'] == 'failure' for row in entries)
    detail = client.get(f"{ENDPOINT}/{entries[0]['id']}", headers=owner).json()
    assert detail['actor_username'] == 'manager' and detail['request_id']
    assert detail['duration_ms'] >= 0
    assert secret not in json.dumps(entries) + json.dumps(detail)
    assert manager['Authorization'] not in json.dumps(detail)
    from app.db import connect
    with connect() as db:
        stored = json.dumps([dict(row) for row in db.execute('SELECT * FROM admin_operation_logs')])
    assert secret not in stored and manager['Authorization'] not in stored


def test_course_management_outside_admin_prefix_and_denied_actions_are_audited(client):
    owner, manager = root(client), login(client, 'manager')
    created = client.post('/api/courses', headers=manager, json={'title': '审计课程', 'description': '', 'member_ids': []})
    assert created.status_code == 201, created.text
    cid = created.json()['id']
    assert client.patch(f'/api/courses/{cid}', headers=manager,
                        json={'title': '更新课程', 'description': '', 'member_ids': []}).status_code == 200
    entries = logs(client, owner, module='courses')['items']
    assert any(row['route'] == '/api/courses' and row['status_code'] == 201 for row in entries)
    assert any(row['route'] == '/api/courses/{course_id}' and str(cid) in row['object_ref'] for row in entries)
    assert client.get('/api/admin/administrators', headers=manager).status_code == 403
    assert any(row['actor_username'] == 'manager' and row['outcome'] == 'denied'
               for row in logs(client, owner, module='administrators')['items'])


def test_read_requests_are_filterable_and_media_heartbeats_are_not_audited(client):
    owner, manager = root(client), login(client, 'manager')
    assert client.get('/api/admin/users', headers=manager).status_code == 200
    read_entries = logs(client, owner, category='read')['items']
    assert any(row['route'] == '/api/admin/users' for row in read_entries)
    assert not any(row['category'] == 'read' for row in logs(client, owner, category='important')['items'])
    with __import__('app.db', fromlist=['connect']).connect() as db:
        before = db.execute('SELECT COUNT(*) FROM admin_operation_logs WHERE actor_id=2').fetchone()[0]
    assert client.get('/api/me', headers=manager).status_code == 200
    client.post('/api/live/lessons/999999/presence', headers=manager, json={})
    with __import__('app.db', fromlist=['connect']).connect() as db:
        after = db.execute('SELECT COUNT(*) FROM admin_operation_logs WHERE actor_id=2').fetchone()[0]
    assert before == after


def test_pagination_filters_and_invalid_query_parameters(client):
    owner, manager = root(client), login(client, 'manager')
    for _ in range(23):
        assert client.get('/api/admin/users', headers=manager).status_code == 200
    first = logs(client, owner, actor_id=2, category='read', page_size=20)
    second = logs(client, owner, actor_id=2, category='read', page=2, page_size=20)
    assert first['total'] == second['total'] == 23
    assert len(first['items']) == 20 and len(second['items']) == 3
    assert not {row['id'] for row in first['items']} & {row['id'] for row in second['items']}
    assert [row['id'] for row in first['items']] == sorted([row['id'] for row in first['items']], reverse=True)
    assert logs(client, owner, actor_id=2, category='read', start_date='2099-01-01')['items'] == []
    for params in ({'page': 0}, {'page_size': 101}, {'outcome': 'unknown'}, {'module': 'unknown'},
                   {'start_date': 'not-date'}, {'start_date': '2026-12-08', 'end_date': '2026-12-01'}):
        assert client.get(ENDPOINT, headers=owner, params=params).status_code == 422


def test_identity_history_survives_admin_rename_and_deletion(client):
    owner = root(client)
    created = client.post('/api/admin/administrators', headers=owner, json={
        'username': 'past-admin', 'password': 'temporary-password', 'admin_permissions': ['users'],
    })
    uid = created.json()['id']
    actor = client.post('/api/login', json={'username': 'past-admin', 'password': 'temporary-password'})
    headers = {'Authorization': 'Bearer ' + actor.json()['token']}
    assert client.get('/api/admin/users', headers=headers).status_code == 200
    assert client.patch(f'/api/admin/administrators/{uid}', headers=owner, json={'username': 'renamed-admin'}).status_code == 200
    assert client.delete(f'/api/admin/administrators/{uid}', headers=owner).status_code == 204
    history = logs(client, owner, actor_id=uid)['items']
    assert history and {row['actor_username'] for row in history} == {'past-admin'}
    filters = client.get(ENDPOINT + '/filters', headers=owner).json()
    assert any(row['id'] == uid and 'past-admin' in row['label'] for row in filters['actors'])


def test_audit_storage_failure_prevents_business_action(client, monkeypatch):
    owner = root(client)
    from app.services import admin_audit
    import sqlite3
    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError('disk unavailable')
    monkeypatch.setattr(admin_audit, 'begin', unavailable)
    response = client.post('/api/admin/users', headers=owner, json={'username': 'must-not-create', 'password': 'secret'})
    assert response.status_code == 503
    from app.db import connect
    with connect() as db:
        assert not db.execute("SELECT 1 FROM users WHERE username='must-not-create'").fetchone()


def test_audit_completion_failure_keeps_unknown_outcome_without_repeating_action(client, monkeypatch):
    owner = root(client)
    from app.services import admin_audit
    import sqlite3
    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError('disk unavailable')
    monkeypatch.setattr(admin_audit, 'finish', unavailable)
    response = client.post('/api/admin/users', headers=owner, json={'username': 'created-once', 'password': 'secret'})
    assert response.status_code == 201
    assert response.headers['X-Admin-Audit-State'] == 'pending'
    from app.db import connect
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM users WHERE username='created-once'").fetchone()[0] == 1
        row = db.execute("SELECT * FROM admin_operation_logs WHERE route='/api/admin/users' AND method='POST'").fetchone()
        assert row['outcome'] == 'pending'


def test_schema_migration_is_idempotent_and_does_not_reset_grants(client):
    from app.db import connect, initialize, SCHEMA_VERSION
    owner = root(client)
    assert client.get('/api/admin/users', headers=owner).status_code == 200
    with connect() as db:
        before = db.execute('SELECT COUNT(*) FROM admin_operation_logs').fetchone()[0]
        db.execute('PRAGMA user_version=60')
    initialize()
    initialize()
    with connect() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == SCHEMA_VERSION == 61
        assert db.execute('SELECT COUNT(*) FROM admin_operation_logs').fetchone()[0] == before
        assert not db.execute('PRAGMA foreign_key_check').fetchall()


def test_pagination_snapshot_ignores_new_records_including_its_own_queries(client):
    owner, manager = root(client), login(client, 'manager')
    for _ in range(5):
        client.get('/api/admin/users', headers=manager)
    first = logs(client, owner, page_size=3)
    for _ in range(3):
        client.get('/api/admin/users', headers=manager)
    second = logs(client, owner, page_size=3, page=2, snapshot_id=first['snapshot_id'])
    assert first['total'] == second['total']
    assert not {row['id'] for row in first['items']} & {row['id'] for row in second['items']}
    assert not any(row['route'] == ENDPOINT and row['outcome'] == 'pending' for row in first['items'])


def test_live_management_failure_is_audited_while_student_calls_are_not(client):
    owner, manager, student = root(client), login(client, 'manager'), login(client, 'alice')
    for actor in (manager, student):
        client.post('/api/live/lessons/999999/start', headers=actor)
        client.patch('/api/live/lessons/999999/members/3', headers=actor, json={'can_speak': True})
    entries = logs(client, owner, module='live')['items']
    assert len(entries) == 2 and {row['actor_username'] for row in entries} == {'manager'}
    assert all(row['outcome'] == 'failure' for row in entries)


def test_backup_export_is_streamed_and_restore_preserves_current_audit_history(client):
    import io
    import zipfile
    from test_backups import export, restore
    from app.db import connect
    owner, manager = root(client), login(client, 'manager')
    content = export(client, owner, ['settings'])
    with zipfile.ZipFile(io.BytesIO(content)) as bundle:
        assert not any('admin_operation_logs' in name for name in bundle.namelist())
    client.get('/api/admin/users', headers=manager)
    with connect() as db:
        old_ids = {row[0] for row in db.execute('SELECT id FROM admin_operation_logs')}
    response = restore(client, owner, content)
    assert response.status_code == 200, response.text
    owner = root(client)
    rows = logs(client, owner, category='sensitive')['items']
    assert any(row['action'] == '导出系统备份' and row['outcome'] == 'success' for row in rows)
    assert any(row['action'] == '恢复系统备份' and row['outcome'] == 'success' for row in rows)
    with connect() as db:
        assert old_ids <= {row[0] for row in db.execute('SELECT id FROM admin_operation_logs')}


def test_login_storage_failure_rolls_back_new_session_and_reports_actionable_error(client, monkeypatch):
    from app.services import admin_audit
    import sqlite3
    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError('private-server-error')
    monkeypatch.setattr(admin_audit, '_insert', unavailable)
    response = client.post('/api/login', json={'username': 'root', 'password': 'root'})
    assert response.status_code == 503
    assert 'private-server-error' not in response.text
    from app.db import connect
    with connect() as db:
        assert not db.execute('SELECT 1 FROM sessions WHERE user_id=1').fetchone()


def test_dates_use_platform_timezone_not_browser_timezone(client, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.services import admin_audit
    owner = root(client)
    with monkeypatch.context() as patch:
        patch.setattr(admin_audit.time, 'time', lambda: datetime(2026, 12, 6, 0, 15, tzinfo=ZoneInfo('Asia/Shanghai')).timestamp())
        client.get('/api/admin/users', headers=owner)
    assert any(row['route'] == '/api/admin/users' for row in logs(client, owner,
        category='read', start_date='2026-12-06', end_date='2026-12-06')['items'])
    assert not any(row['route'] == '/api/admin/users' for row in logs(client, owner,
        category='read', start_date='2026-12-05', end_date='2026-12-05')['items'])


@pytest.mark.parametrize('path,method,module', [
    ('/api/admin/users', 'POST', 'users'),
    ('/api/admin/question-bank', 'POST', 'interview_bank'),
    ('/api/admin/training/questions', 'POST', 'training'),
    ('/api/admin/coding/questions', 'POST', 'coding'),
    ('/api/admin/contests', 'POST', 'contests'),
    ('/api/admin/announcements', 'POST', 'announcements'),
    ('/api/admin/home-layout', 'PUT', 'home_layout'),
    ('/api/admin/credit-settings', 'PATCH', 'credits'),
    ('/api/admin/service-packages', 'POST', 'packages'),
    ('/api/admin/model-settings', 'PATCH', 'system_settings'),
    ('/api/admin/trends/generate', 'POST', 'trends'),
    ('/api/courses', 'POST', 'courses'),
])
def test_all_management_modules_capture_validation_failures(client, path, method, module):
    owner, manager = root(client), login(client, 'manager')
    response = client.request(method, path, headers=manager, json={'audit-invalid-input': True})
    assert response.status_code == 422, response.text
    assert any(row['route'] == path and row['status_code'] == 422
               for row in logs(client, owner, module=module)['items'])


def test_stream_interruption_is_pending_and_middleware_does_not_read_request_body(client):
    from fastapi import APIRouter
    from app.db import connect
    from app.services.admin_audit_middleware import AdminAuditMiddleware
    owner = root(client)
    router = APIRouter()
    @router.get('/api/admin/streaming-check')
    def unused_route():
        pass
    sent = []
    async def endpoint(scope, receive, send):
        await send({'type': 'http.response.start', 'status': 200, 'headers': []})
        await send({'type': 'http.response.body', 'body': b'first chunk', 'more_body': True})
        raise RuntimeError('not retained in audit history')
    async def never_read():
        raise AssertionError('audit must not read the body')
    async def send(message):
        sent.append(message)
    middleware = AdminAuditMiddleware(endpoint, [router])
    scope = {'type': 'http', 'path': '/api/admin/streaming-check', 'root_path': '', 'method': 'GET',
             'headers': [(b'authorization', owner['Authorization'].encode())], 'client': ('127.0.0.1', 12),
             'query_string': b'password=never-store-query'}
    with pytest.raises(RuntimeError):
        asyncio.run(middleware(scope, never_read, send))
    assert len(sent) == 2 and sent[1]['body'] == b'first chunk'
    with connect() as db:
        row = db.execute("SELECT * FROM admin_operation_logs WHERE route='/api/admin/streaming-check'").fetchone()
        assert row['outcome'] == 'pending'
        assert 'never-store' not in str(dict(row)) and 'not retained' not in str(dict(row))


def test_shared_markdown_uploads_are_audited_but_embedded_media_reads_are_not(client):
    owner, manager = root(client), login(client, 'manager')
    response = client.post('/api/question-markdown/images', headers=manager)
    assert response.status_code == 422
    entries = logs(client, owner)['items']
    assert any(row['route'] == '/api/question-markdown/images' for row in entries)
    from app.db import connect
    with connect() as db:
        before = db.execute('SELECT COUNT(*) FROM admin_operation_logs WHERE actor_id=2').fetchone()[0]
    client.get('/api/admin/interviews/99999/answers/1/audio', headers=manager)
    client.get('/api/admin/announcements/assets/does-not-exist', headers=manager)
    with connect() as db:
        assert db.execute('SELECT COUNT(*) FROM admin_operation_logs WHERE actor_id=2').fetchone()[0] == before


def test_deletion_preview_batch_and_retained_cleanup_record(client):
    owner = root(client)
    login(client, 'manager')
    ids = [row['id'] for row in logs(client, owner)['items']]
    selection = {'mode': 'selected', 'entry_ids': ids}
    preview = client.post(ENDPOINT + '/deletion-preview', headers=owner, json=selection)
    assert preview.status_code == 200, preview.text
    assert preview.json()['count'] == len(ids)
    assert client.get(f'{ENDPOINT}/{ids[0]}', headers=owner).status_code == 200
    response = client.post(ENDPOINT + '/delete', headers=owner, json={**selection,
        'snapshot_id': preview.json()['snapshot_id'], 'expected_count': len(ids)})
    assert response.status_code == 200, response.text
    assert response.json()['deleted_count'] == len(ids)
    assert client.get(f'{ENDPOINT}/{ids[0]}', headers=owner).status_code == 404
    cleanup = [row for row in logs(client, owner)['items'] if row['action'] == '批量删除操作日志']
    assert cleanup and cleanup[0]['category'] == 'sensitive' and cleanup[0]['outcome'] == 'success'
    assert cleanup[0]['object_ref'] == f'deleted_count={len(ids)}'


def test_log_cleanup_is_root_only_and_rejects_unsafe_targets(client):
    owner = root(client)
    selection = {'mode': 'selected', 'entry_ids': [1]}
    for actor, status in [(login(client, 'manager'), 403), (login(client, 'alice'), 403), ({}, 401)]:
        for suffix in ('/deletion-preview', '/delete'):
            assert client.post(ENDPOINT + suffix, headers=actor, json={**selection,
                'snapshot_id': 1, 'expected_count': 1}).status_code == status
    for bad in ({'mode': 'selected', 'entry_ids': []}, {'mode': 'selected', 'entry_ids': [0]},
                {'mode': 'selected', 'entry_ids': [1, 1]}, {'mode': 'time'},
                {'mode': 'time', 'start_date': '2026-12-06', 'end_date': '2026-12-01'},
                {'mode': 'time', 'start_date': '2026-12-01', 'end_date': '9999-12-31'},
                {'mode': 'selected', 'entry_ids': [True]},
                {'mode': 'selected', 'entry_ids': [1], 'start_date': '2026-12-01'},
                {'mode': 'time', 'start_date': '2026-12-01', 'end_date': '2026-12-02', 'entry_ids': [1]}):
        assert client.post(ENDPOINT + '/deletion-preview', headers=owner, json=bad).status_code == 422, bad
    assert client.post(ENDPOINT + '/delete', headers=owner, json=selection).status_code == 422


def test_log_cleanup_count_conflict_rolls_back_all_targets(client):
    owner = root(client)
    ids = [row['id'] for row in logs(client, owner)['items']]
    response = client.post(ENDPOINT + '/delete', headers=owner, json={
        'mode': 'selected', 'entry_ids': ids, 'snapshot_id': max(ids), 'expected_count': len(ids) + 1})
    assert response.status_code == 409
    for entry_id in ids:
        assert client.get(f'{ENDPOINT}/{entry_id}', headers=owner).status_code == 200


def test_time_cleanup_uses_inclusive_local_days_and_frozen_snapshot(client):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.db import connect
    from app.services import admin_audit
    owner = root(client)
    local = ZoneInfo('Asia/Shanghai')
    with connect() as db:
        ids = []
        for day in (1, 2, 3):
            ids.append(admin_audit._insert(db, {'id': 1, 'username': 'root', 'is_superadmin': True}, {
                'module': 'users', 'category': 'mutation', 'action': '测试', 'object_ref': '',
                'method': 'PATCH', 'route': '/api/admin/users/{uid}'}))
            db.execute("UPDATE admin_operation_logs SET created=?,outcome='success' WHERE id=?",
                (datetime(2025, 1, day, tzinfo=local).timestamp(), ids[-1]))
    selection = {'mode': 'time', 'start_date': '2025-01-01', 'end_date': '2025-01-02'}
    preview = client.post(ENDPOINT + '/deletion-preview', headers=owner, json=selection).json()
    assert preview['count'] == 2
    with connect() as db:
        late = admin_audit._insert(db, {'id': 1, 'username': 'root', 'is_superadmin': True}, {
            'module': 'users', 'category': 'mutation', 'action': '稍后新增', 'object_ref': '',
            'method': 'PATCH', 'route': '/api/admin/users/{uid}'})
        db.execute('UPDATE admin_operation_logs SET created=? WHERE id=?',
            (datetime(2025, 1, 1, tzinfo=local).timestamp(), late))
    response = client.post(ENDPOINT + '/delete', headers=owner, json={**selection,
        'snapshot_id': preview['snapshot_id'], 'expected_count': 2})
    assert response.status_code == 200 and response.json()['deleted_count'] == 2
    with connect() as db:
        assert not db.execute('SELECT 1 FROM admin_operation_logs WHERE id IN (?,?)', ids[:2]).fetchone()
        assert db.execute('SELECT 1 FROM admin_operation_logs WHERE id=?', (ids[2],)).fetchone()
        assert db.execute('SELECT 1 FROM admin_operation_logs WHERE id=?', (late,)).fetchone()


def test_single_record_cleanup_and_missing_target(client):
    owner = root(client)
    target = logs(client, owner)['items'][0]['id']
    selection = {'mode': 'selected', 'entry_ids': [target]}
    preview = client.post(ENDPOINT + '/deletion-preview', headers=owner, json=selection).json()
    assert preview['count'] == 1
    deleted = client.post(ENDPOINT + '/delete', headers=owner, json={**selection,
        'snapshot_id': preview['snapshot_id'], 'expected_count': 1})
    assert deleted.status_code == 200 and deleted.json()['deleted_count'] == 1
    assert any(row['action'] == '删除单条操作日志' for row in logs(client, owner)['items'])
    missing = client.post(ENDPOINT + '/deletion-preview', headers=owner, json=selection).json()
    assert missing['count'] == 0
    assert client.post(ENDPOINT + '/delete', headers=owner, json={**selection,
        'snapshot_id': missing['snapshot_id'], 'expected_count': 1}).status_code == 409


@pytest.mark.parametrize('method,path,expected', [
    ('DELETE', '/api/admin/interviews/{iid}', '删除用户面试记录及媒体文件'),
    ('POST', '/api/admin/voucher-packages', '新增卡密套餐'),
    ('DELETE', '/api/admin/voucher-packages/{package}', '删除卡密套餐及其卡密'),
    ('POST', '/api/admin/vouchers', '批量生成积分卡密'),
    ('GET', '/api/admin/vouchers/export', '导出积分卡密'),
    ('POST', '/api/admin/service-packages', '新增服务套餐'),
    ('POST', '/api/admin/users/{uid}/package-purchases', '为用户开通套餐服务'),
    ('POST', '/api/admin/users/{uid}/package-purchases/{purchase_id}/benefits/retry', '重试套餐权益发放'),
    ('POST', '/api/courses/sections/{section_id}/lessons', '新增课程小节'),
    ('PUT', '/api/courses/assets/{asset_id}/markdown', '保存课时 Markdown 正文'),
    ('PUT', '/api/courses/lessons/{lesson_id}/items', '编排课时内容'),
    ('POST', '/api/admin/coding/import-luogu', '从洛谷导入算法题'),
    ('POST', '/api/admin/training/questions/{qid}/review', '审核训练题目'),
    ('POST', '/api/admin/backups/export', '导出系统备份'),
    ('GET', '/api/admin/operation-logs/{entry_id}', '查看操作日志详情'),
])
def test_audit_actions_describe_business_resources_and_named_commands(method, path, expected):
    from app.services.admin_audit_actions import action_label
    assert action_label(path, method) == expected


def test_legacy_audit_labels_are_refined_without_rewriting_stored_history(client):
    from app.db import connect
    from app.services import admin_audit
    owner = root(client)
    with connect() as db:
        entry_id = admin_audit._insert(db, {'id': 1, 'username': 'root', 'is_superadmin': True}, {
            'module': 'credits', 'category': 'mutation', 'action': '新增或执行积分与卡密',
            'object_ref': '', 'method': 'POST', 'route': '/api/admin/voucher-packages'})
    row = client.get(f'{ENDPOINT}/{entry_id}', headers=owner).json()
    assert row['action'] == '新增卡密套餐'
    with connect() as db:
        assert db.execute('SELECT action FROM admin_operation_logs WHERE id=?', (entry_id,)).fetchone()[0] == '新增或执行积分与卡密'


def test_user_update_logs_only_field_labels_never_field_values(client):
    owner = root(client)
    response = client.patch('/api/admin/users/3', headers=owner, json={'points': 17, 'can_exam': False})
    assert response.status_code == 200, response.text
    changed = next(row for row in logs(client, owner)['items'] if row['route'] == '/api/admin/users/{uid}')
    assert changed['action'] == '修改用户：积分余额、上机考试权限'
    assert changed['object_ref'] == 'uid=3'


def test_feishu_shared_identity_controls_are_root_only_but_status_follows_settings_grant(client):
    manager = login(client, 'manager')
    assert client.get('/api/feishu/oauth/status', headers=manager).status_code == 200
    assert client.post('/api/feishu/oauth/connect', headers=manager).status_code == 403
    assert client.delete('/api/feishu/oauth/connection', headers=manager).status_code == 403
    from app.db import connect
    with connect() as db:
        db.execute("DELETE FROM admin_permissions WHERE user_id=(SELECT id FROM users WHERE username='manager') AND permission='system_settings'")
    assert client.get('/api/feishu/oauth/status', headers=manager).status_code == 403


def test_every_audited_management_route_has_a_specific_business_action(client):
    from app.main import app, API_ROUTERS
    from fastapi.routing import APIRoute
    from app.services.admin_audit_middleware import operation
    from app.services.admin_audit_actions import action_label
    routes = [route for router in API_ROUTERS for route in router.routes if isinstance(route, APIRoute)]
    routes += [route for route in app.routes if isinstance(route, APIRoute)]
    for route in routes:
        for method in route.methods:
            if operation(route, method, {}, '') and route.path != '/api/logout':
                assert action_label(route.path, method), (method, route.path)


def test_sensitive_configuration_summaries_keep_field_names_without_values(client):
    owner = root(client)
    response = client.patch('/api/admin/credit-settings', headers=owner,
                            json={'interview_points_cost': 6, 'leaderboard_rewards': [3, 2, 1]})
    assert response.status_code == 200, response.text
    row = next(row for row in logs(client, owner)['items'] if row['route'] == '/api/admin/credit-settings')
    assert row['action'] == '修改积分规则：模拟面试兑换价格、每周排行榜奖励'
    assert client.patch('/api/admin/administrators/1', headers=owner,
                        json={'username': 'renamed-root'}).status_code == 200
    row = next(row for row in logs(client, owner)['items'] if row['route'] == '/api/admin/administrators/{uid}')
    assert row['action'] == '修改管理员账号：登录名'
    assert row['actor_username'] == 'root'
