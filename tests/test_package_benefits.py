"""Package benefits use purchase snapshots and grant local access only once."""
from test_system import client, login
from test_service_packages import setup_accounts, create_package
from test_course_access import paid_course
from test_course_learning import create_ready_course
import pytest


@pytest.fixture(autouse=True)
def manual_feishu_worker(monkeypatch):
    """Drive scheduled checks explicitly so lifecycle threads cannot race assertions."""
    from app.services import package_benefits
    monkeypatch.setattr(package_benefits, 'start', lambda: None)


def test_purchase_opens_modules_awards_points_and_enrolls_courses_once(client):
    from app.db import connect
    manager, alice, bob, bid = setup_accounts(client)
    paid = paid_course(client, manager)
    private = create_ready_course(client, manager, '套餐私域课程', access_mode='roster', member_ids=[])
    with connect() as db:
        db.execute('UPDATE users SET can_training=0,can_coding=0,can_practice=0,can_interview=0,can_exam=0 WHERE id=?', (bid,))
    benefits = {'modules': ['training', 'coding', 'interview', 'exam'], 'gift_points': 21,
                'course_ids': [paid['id'], private['id']], 'feishu_chat_ids': [], 'feishu_resources': []}
    package = create_package(client, manager, benefits=benefits)
    assert package['benefits'] == benefits
    path = f'/api/admin/users/{bid}/package-purchases'
    response = client.post(path, headers=manager, json={'package_id': package['id']})
    assert response.status_code == 201, response.text
    me = client.get('/api/me', headers=bob).json()
    assert me['points'] == 21
    assert all(me[key] for key in ('can_training', 'can_coding', 'can_interview', 'can_exam'))
    for course in (paid, private):
        detail = client.get(f"/api/courses/{course['id']}", headers=bob)
        assert detail.status_code == 200, detail.text
        assert detail.json()['is_enrolled']
        assert client.get(f"/api/courses/lessons/{course['sections'][0]['lessons'][0]['id']}", headers=bob).status_code == 200
        assert client.get(f"/api/live/courses/{course['id']}", headers=bob).status_code == 200
    managed_course = client.get(f"/api/courses/{private['id']}", headers=manager).json()
    package_student = next(row for row in managed_course['enrollment_summary']['students'] if row['id'] == bid)
    assert package_student['source'] == '套餐授权'
    assert package_student['started'] is False
    assert any(row['id'] == package['id'] and row['name'] == package['name']
               for row in managed_course['package_access_packages'])
    mine = client.get('/api/courses?scope=mine', headers=bob).json()['items']
    assert {paid['id'], private['id']} <= {row['id'] for row in mine}
    from datetime import date, timedelta
    with connect() as db:
        db.execute('UPDATE package_course_grants SET access_end_date=? WHERE user_id=? AND course_id=?',
                   ((date.today() - timedelta(days=1)).isoformat(), bid, paid['id']))
    assert client.get(f"/api/courses/{paid['id']}", headers=bob).status_code == 404
    assert paid['id'] not in [row['id'] for row in client.get('/api/courses?scope=mine', headers=bob).json()['items']]
    assert client.post(path, headers=manager, json={'package_id': package['id']}).status_code == 409
    assert client.get('/api/me', headers=bob).json()['points'] == 21
    changed = client.patch(f"/api/admin/service-packages/{package['id']}", headers=manager,
                           json={'benefits': {**benefits, 'gift_points': 999}})
    assert changed.status_code == 200
    assert client.get('/api/me', headers=bob).json()['points'] == 21
    detail = client.get(path, headers=manager).json()['items'][0]
    grants = client.get(f"{path}/{detail['id']}/benefits", headers=manager).json()
    assert grants['benefits']['gift_points'] == 21
    assert all(g['status'] == 'granted' for g in grants['grants'])
    assert client.get(f"/api/profile/referrals/{bid}/package-purchases", headers=alice).json() == client.get(path, headers=manager).json()
    assert client.get(f"{path}/{detail['id']}/benefits", headers=alice).status_code == 403
    assert client.delete(f"{path}/{detail['id']}", headers=manager).status_code == 204
    assert client.get('/api/me', headers=bob).json()['points'] == 0
    assert client.get(f"/api/courses/{private['id']}", headers=bob).status_code == 404
    assert client.post(path, headers=manager, json={'package_id': package['id']}).status_code == 201
    assert client.get('/api/me', headers=bob).json()['points'] == 999
    assert client.get(f"/api/courses/{private['id']}", headers=bob).status_code == 200


def test_removing_package_claws_back_points_without_overdraft_or_duplicate_debit(client):
    from app.db import connect

    manager, _, bob, uid = setup_accounts(client)
    package = create_package(client, manager, benefits={'gift_points': 10})
    path = f'/api/admin/users/{uid}/package-purchases'
    purchase = client.post(path, headers=manager, json={'package_id': package['id']})
    assert purchase.status_code == 201, purchase.text
    purchase_id = purchase.json()['items'][0]['id']
    assert client.get('/api/me', headers=bob).json()['points'] == 10

    # Spend some of the package gift before the administrator removes the package.
    with connect() as db:
        db.execute('UPDATE users SET points=4 WHERE id=?', (uid,))
    assert client.delete(f'{path}/{purchase_id}', headers=manager).status_code == 204
    assert client.get('/api/me', headers=bob).json()['points'] == 0
    with connect() as db:
        reversal = db.execute("""SELECT delta,balance_after FROM points_ledger
            WHERE user_id=? AND kind='package_gift_reversal' AND reference=?""",
            (uid, str(purchase_id))).fetchone()
        assert tuple(reversal) == (-4, 0)

    assert client.delete(f'{path}/{purchase_id}', headers=manager).status_code == 404
    assert client.post(path, headers=manager, json={'package_id': package['id']}).status_code == 201
    assert client.get('/api/me', headers=bob).json()['points'] == 10
    with connect() as db:
        assert db.execute("""SELECT COUNT(*) FROM points_ledger
            WHERE user_id=? AND kind='package_gift_reversal' AND reference=?""",
            (uid, str(purchase_id))).fetchone()[0] == 1


def test_package_module_permissions_are_source_scoped_and_reversible(client):
    from app.db import connect
    manager, _, bob, uid = setup_accounts(client)
    with connect() as db:
        db.execute('UPDATE users SET can_training=0,can_coding=0,can_practice=0,can_interview=0,can_exam=0 WHERE id=?', (uid,))
    first = create_package(client, manager, benefits={'modules': ['training', 'coding']})
    second = create_package(client, manager, benefits={'modules': ['coding']})
    path = f'/api/admin/users/{uid}/package-purchases'
    purchase1 = client.post(path, headers=manager, json={'package_id': first['id']}).json()['items'][0]['id']
    assert client.get('/api/me', headers=bob).json()['can_training'] is True
    assert client.get('/api/me', headers=bob).json()['can_coding'] is True

    purchase2 = client.post(path, headers=manager, json={'package_id': second['id']}).json()['items'][0]['id']
    assert client.delete(f'{path}/{purchase1}', headers=manager).status_code == 204
    me = client.get('/api/me', headers=bob).json()
    assert me['can_training'] is False
    assert me['can_coding'] is True

    assert client.delete(f'{path}/{purchase2}', headers=manager).status_code == 204
    me = client.get('/api/me', headers=bob).json()
    assert me['can_training'] is False
    assert me['can_coding'] is False


def test_rebuying_removed_package_regrants_its_gift_and_module_permissions(client):
    from app.db import connect
    manager, _, bob, uid = setup_accounts(client)
    with connect() as db:
        db.execute('UPDATE users SET can_training=0,can_coding=0,can_practice=0,can_interview=0,can_exam=0 WHERE id=?', (uid,))
    package = create_package(client, manager, benefits={'gift_points': 5, 'modules': ['interview']})
    path = f'/api/admin/users/{uid}/package-purchases'
    first = client.post(path, headers=manager, json={'package_id': package['id']}).json()['items'][0]['id']
    assert client.get('/api/me', headers=bob).json()['points'] == 5
    assert client.delete(f'{path}/{first}', headers=manager).status_code == 204
    assert client.get('/api/me', headers=bob).json()['can_interview'] is False

    assert client.post(path, headers=manager, json={'package_id': package['id']}).status_code == 201
    me = client.get('/api/me', headers=bob).json()
    assert me['points'] == 5
    assert me['can_interview'] is True


def test_package_removal_preserves_independently_enabled_user_permission(client):
    from app.db import connect
    manager, _, bob, uid = setup_accounts(client)
    with connect() as db:
        db.execute('UPDATE users SET can_training=0,can_coding=0,can_practice=0,can_interview=1,can_exam=0 WHERE id=?', (uid,))
    package = create_package(client, manager, benefits={'modules': ['interview']})
    base = f'/api/admin/users/{uid}/package-purchases'
    purchase = client.post(base, headers=manager, json={'package_id': package['id']}).json()['items'][0]['id']
    assert client.delete(f'{base}/{purchase}', headers=manager).status_code == 204
    assert client.get('/api/me', headers=bob).json()['can_interview'] is True


def test_package_removal_queues_feishu_chat_and_organization_cleanup(client, monkeypatch):
    from app.services import feishu_permissions, package_benefits
    from app.db import connect
    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager, benefits={'feishu_chat_ids': ['oc_classroom']})
    monkeypatch.setattr(feishu_permissions, 'invite_user', lambda recipient: {
        'status': 'already_member', 'user_id': 'ou_student',
    })
    monkeypatch.setattr(feishu_permissions, '_require_active_member', lambda user_id: None)
    monkeypatch.setattr(feishu_permissions, 'add_chat_member', lambda chat_id, user_id: None)
    monkeypatch.setattr(feishu_permissions, 'is_chat_member', lambda chat, user: True)
    base = f'/api/admin/users/{uid}/package-purchases'
    purchase = client.post(base, headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    }).json()['items'][0]['id']
    assert client.delete(f'{base}/{purchase}', headers=manager).status_code == 204

    with connect() as db:
        jobs = db.execute('SELECT kind,target,payload,status FROM package_benefit_removals ORDER BY id').fetchall()
        assert {(row['kind'], row['target'], row['status']) for row in jobs} == {
            ('chat', 'oc_classroom', 'pending'), ('organization', 'ou_student', 'pending')}
    assert client.get(base, headers=manager).json()['removals'][0]['status'] == 'pending'

    removed_chats, removed_users = [], []
    monkeypatch.setattr(feishu_permissions, 'remove_chat_member', lambda chat, user: removed_chats.append((chat, user)))
    monkeypatch.setattr(feishu_permissions, 'remove_tenant_user', lambda user: removed_users.append(user))
    assert package_benefits.process_pending_removals() == 2
    assert removed_chats == [('oc_classroom', 'ou_student')]
    assert removed_users == ['ou_student']


def test_admin_clear_removal_history_hides_records_without_cancelling_cleanup(client, monkeypatch):
    from app.services import feishu_permissions, package_benefits
    from app.db import connect
    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager, benefits={'feishu_chat_ids': ['oc_classroom']})
    monkeypatch.setattr(feishu_permissions, 'invite_user', lambda recipient: {
        'status': 'already_member', 'user_id': 'ou_student',
    })
    monkeypatch.setattr(feishu_permissions, '_require_active_member', lambda user_id: None)
    monkeypatch.setattr(feishu_permissions, 'add_chat_member', lambda chat_id, user_id: None)
    monkeypatch.setattr(feishu_permissions, 'is_chat_member', lambda chat, user: True)
    base = f'/api/admin/users/{uid}/package-purchases'
    purchase = client.post(base, headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    }).json()['items'][0]['id']
    assert client.delete(f'{base}/{purchase}', headers=manager).status_code == 204
    assert client.get(base, headers=manager).json()['removals']

    response = client.delete(f'/api/admin/users/{uid}/package-benefit-removals', headers=manager)

    assert response.status_code == 204, response.text
    assert 'removals' not in client.get(base, headers=manager).json()
    with connect() as db:
        jobs = db.execute('SELECT status,dismissed FROM package_benefit_removals ORDER BY id').fetchall()
    assert len(jobs) == 2
    assert all(row['status'] == 'pending' and row['dismissed'] == 1 for row in jobs)

    removed_chats, removed_users = [], []
    monkeypatch.setattr(feishu_permissions, 'remove_chat_member', lambda chat, user: removed_chats.append((chat, user)))
    monkeypatch.setattr(feishu_permissions, 'remove_tenant_user', lambda user: removed_users.append(user))
    assert package_benefits.process_pending_removals() == 2
    assert removed_chats == [('oc_classroom', 'ou_student')]
    assert removed_users == ['ou_student']
    assert 'removals' not in client.get(base, headers=manager).json()


def test_failed_package_removal_is_not_retried_every_worker_cycle(client, monkeypatch):
    import time
    from app.db import connect
    from app.services import feishu_permissions as feishu, package_benefits
    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager)
    purchase = client.post(f'/api/admin/users/{uid}/package-purchases', headers=manager,
                           json={'package_id': package['id']}).json()['items'][0]['id']
    with connect() as db:
        db.execute('''INSERT INTO package_benefit_removals
            (purchase_id,user_id,kind,target,payload,status,updated)
            VALUES (?,?,'chat','oc_classroom',?,'pending',?)''',
            (purchase, uid, '{"user_id":"ou_student"}', time.time()))
    calls = []
    def fail(chat, user):
        calls.append((chat, user))
        raise feishu.GrantError('目标用户仍在群中，飞书未能移除')
    monkeypatch.setattr(feishu, 'remove_chat_member', fail)

    assert package_benefits.process_pending_removals() == 1
    assert package_benefits.process_pending_removals() == 0
    assert calls == [('oc_classroom', 'ou_student')]
    with connect() as db:
        removal = db.execute('SELECT status,attempts FROM package_benefit_removals').fetchone()
    assert (removal['status'], removal['attempts']) == ('failed', 1)


def test_admin_can_manually_retry_a_failed_package_removal(client, monkeypatch):
    import time
    from app.db import connect
    from app.services import package_benefits
    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager)
    purchase = client.post(f'/api/admin/users/{uid}/package-purchases', headers=manager,
                           json={'package_id': package['id']}).json()['items'][0]['id']
    with connect() as db:
        db.execute('''INSERT INTO package_benefit_removals
            (purchase_id,user_id,kind,target,payload,status,attempts,error,updated)
            VALUES (?,?,'chat','oc_classroom',?,'failed',1,'飞书暂未移除',?)''',
            (purchase, uid, '{"user_id":"ou_student"}', time.time()))
    monkeypatch.setattr(package_benefits, 'process_pending_removals', lambda: 0)

    response = client.post(f'/api/admin/users/{uid}/package-purchases/{purchase}/benefits/retry',
                           headers=manager)

    assert response.status_code == 202, response.text
    with connect() as db:
        removal = db.execute('SELECT status,error FROM package_benefit_removals').fetchone()
    assert (removal['status'], removal['error']) == ('pending', '')


def test_removing_one_package_keeps_shared_feishu_access_until_last_package(client, monkeypatch):
    from app.db import connect
    manager, _, _, uid = setup_accounts(client)
    first = create_package(client, manager, name='群聊套餐 A', benefits={'feishu_chat_ids': ['oc_classroom']})
    second = create_package(client, manager, name='群聊套餐 B', benefits={'feishu_chat_ids': ['oc_classroom']})
    base = f'/api/admin/users/{uid}/package-purchases'
    first_id = client.post(base, headers=manager, json={'package_id': first['id'],
        'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'}}).json()['items'][0]['id']
    second_id = client.post(base, headers=manager, json={'package_id': second['id'],
        'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'}}).json()['items'][0]['id']
    with connect() as db:
        db.execute("UPDATE package_benefit_grants SET payload=json_set(payload,'$.invited_user_id','ou_student') WHERE kind='feishu'")
    assert client.delete(f'{base}/{first_id}', headers=manager).status_code == 204
    with connect() as db:
        assert db.execute('SELECT COUNT(*) FROM package_benefit_removals').fetchone()[0] == 0
    assert client.delete(f'{base}/{second_id}', headers=manager).status_code == 204
    with connect() as db:
        jobs = db.execute('SELECT kind FROM package_benefit_removals ORDER BY kind').fetchall()
        assert [row['kind'] for row in jobs] == ['chat', 'organization']


def test_pending_feishu_removal_is_cancelled_if_a_new_package_needs_access(client, monkeypatch):
    from app.db import connect
    from app.services import feishu_permissions, package_benefits
    manager, _, _, uid = setup_accounts(client)
    first = create_package(client, manager, name='旧套餐', benefits={'feishu_chat_ids': ['oc_classroom']})
    base = f'/api/admin/users/{uid}/package-purchases'
    purchase = client.post(base, headers=manager, json={'package_id': first['id'],
        'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'}}).json()['items'][0]['id']
    with connect() as db:
        db.execute("UPDATE package_benefit_grants SET payload=json_set(payload,'$.invited_user_id','ou_student') WHERE kind='feishu'")
    assert client.delete(f'{base}/{purchase}', headers=manager).status_code == 204
    second = create_package(client, manager, name='新套餐', benefits={'feishu_chat_ids': ['oc_classroom']})
    assert client.post(base, headers=manager, json={'package_id': second['id'],
        'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'}}).status_code == 201
    removed = []
    monkeypatch.setattr(feishu_permissions, 'remove_chat_member', lambda *args: removed.append(args))
    monkeypatch.setattr(feishu_permissions, 'remove_tenant_user', lambda *args: removed.append(args))
    assert package_benefits.process_pending_removals() == 2
    assert removed == []
    with connect() as db:
        assert {row['status'] for row in db.execute('SELECT status FROM package_benefit_removals')} == {'skipped'}


def test_removal_reconciliation_catches_invitation_finishing_after_package_removal(client, monkeypatch):
    from app.db import connect
    from app.services import feishu_permissions, package_benefits
    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager, benefits={'feishu_chat_ids': ['oc_classroom']})
    base = f'/api/admin/users/{uid}/package-purchases'
    purchase = client.post(base, headers=manager, json={'package_id': package['id'],
        'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'}}).json()['items'][0]['id']
    assert client.delete(f'{base}/{purchase}', headers=manager).status_code == 204
    with connect() as db:
        db.execute("UPDATE package_benefit_grants SET payload=json_set(payload,'$.invited_user_id','ou_student') WHERE kind='feishu'")
    removed = []
    monkeypatch.setattr(feishu_permissions, 'remove_chat_member', lambda *args: removed.append(args))
    monkeypatch.setattr(feishu_permissions, 'remove_tenant_user', lambda *args: removed.append(args))
    assert package_benefits.process_pending_removals() == 2
    assert removed == [('oc_classroom', 'ou_student'), ('ou_student',)]


def test_contest_package_selection_grants_existing_package_members(client):
    import time
    manager, _, bob, bid = setup_accounts(client)
    now = time.time()
    package = create_package(client, manager)
    contest = client.post('/api/admin/contests', headers=manager, json={
        'title': '套餐专属模拟赛', 'starts': now - 10, 'ends': now + 3600,
        'package_ids': [package['id']],
        'problems': [{'title': '加法', 'statement': '计算 A+B', 'remote_problem_id': 'P1001'}],
    })
    assert contest.status_code == 200, contest.text
    cid = contest.json()['id']
    path = f'/api/admin/users/{bid}/package-purchases'
    assert client.get(f'/api/contests/{cid}', headers=bob).status_code == 403
    purchase = client.post(path, headers=manager, json={'package_id': package['id']})
    assert purchase.status_code == 201, purchase.text
    assert client.get(f'/api/contests/{cid}', headers=bob).status_code == 200
    purchase_id = purchase.json()['items'][0]['id']
    roster = client.get(f'/api/admin/contests/{cid}/participants', headers=manager).json()
    assert roster['participant_ids'] == []
    assert roster['package_ids'] == [package['id']]
    assert roster['package_participant_ids'] == [bid]
    assert any(item['id'] == package['id'] and item['name'] == package['name']
               for item in roster['available_packages'])
    contest_payload = {'title': '套餐专属模拟赛', 'starts': now - 10, 'ends': now + 3600,
                       'participant_ids': [], 'package_ids': []}
    updated = client.put(f'/api/admin/contests/{cid}', headers=manager, json=contest_payload)
    assert updated.status_code == 200, updated.text
    assert client.get(f'/api/contests/{cid}', headers=bob).status_code == 403
    contest_payload['package_ids'] = [package['id']]
    assert client.put(f'/api/admin/contests/{cid}', headers=manager, json=contest_payload).status_code == 200
    assert client.delete(f'{path}/{purchase_id}', headers=manager).status_code == 204
    assert client.get(f'/api/contests/{cid}', headers=bob).status_code == 403


def test_package_benefits_do_not_configure_contest_access(client):
    manager, *_ = setup_accounts(client)
    response = client.post('/api/admin/service-packages', headers=manager, json={
        'name': '无效比赛权益', 'price_yuan': '10', 'benefits': {'contest_ids': [999999]},
    })
    assert response.status_code == 422


def test_package_editor_chat_options_return_available_group_names(client, monkeypatch):
    from app.services import feishu_permissions
    manager, _, _, _ = setup_accounts(client)
    monkeypatch.setattr(feishu_permissions, 'list_chats', lambda: [
        {'chat_id': 'oc_classroom', 'name': '复试答疑群'},
    ])
    response = client.get('/api/admin/feishu/chats', headers=manager)
    assert response.status_code == 200, response.text
    assert response.json() == [{'chat_id': 'oc_classroom', 'name': '复试答疑群'}]
    _, alice, _, _ = setup_accounts(client)
    assert client.get('/api/admin/feishu/chats', headers=alice).status_code == 403


def test_package_benefits_store_selected_feishu_chats(client):
    manager, *_ = setup_accounts(client)
    created = create_package(client, manager, benefits={'feishu_chat_ids': ['oc_classroom']})
    assert created['benefits']['feishu_chat_ids'] == ['oc_classroom']
    invalid = client.post('/api/admin/service-packages', headers=manager, json={
        'name': '无效群聊', 'price_yuan': '10', 'benefits': {'feishu_chat_ids': ['not-a-chat-id']},
    })
    assert invalid.status_code == 422


def test_existing_package_without_chat_field_can_still_be_purchased(client):
    import json
    from app.db import connect
    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager)
    legacy = dict(package['benefits'])
    legacy.pop('feishu_chat_ids')
    with connect() as db:
        db.execute('UPDATE service_packages SET benefits=? WHERE id=?', (json.dumps(legacy), package['id']))
    response = client.post(f'/api/admin/users/{uid}/package-purchases', headers=manager,
                           json={'package_id': package['id']})
    assert response.status_code == 201, response.text


def test_group_list_errors_are_actionable_and_not_cached(client, monkeypatch):
    from app.services import feishu_permissions
    manager, *_ = setup_accounts(client)
    def unavailable():
        raise feishu_permissions.GrantError('请启用机器人并发布应用版本后重试')
    monkeypatch.setattr(feishu_permissions, 'list_chats', unavailable)
    response = client.get('/api/admin/feishu/chats', headers=manager)
    assert response.status_code == 503
    assert response.json()['detail'] == '请启用机器人并发布应用版本后重试'
    assert response.headers['cache-control'] == 'no-store'


def test_chat_package_purchase_validates_feishu_recipient_before_recording(client):
    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager, benefits={'feishu_chat_ids': ['oc_classroom']})
    response = client.post(f'/api/admin/users/{uid}/package-purchases', headers=manager, json={
        'package_id': package['id'],
        'feishu_recipient': {'member_type': 'mobile', 'member_id': 'not-a-phone'},
    })
    assert response.status_code == 422
    assert response.json()['detail'] == '请输入 11 位手机号或含国际区号的手机号'
    assert client.get(f'/api/admin/users/{uid}/package-purchases', headers=manager).json()['items'] == []


def test_package_purchase_adds_member_to_selected_feishu_chat(client, monkeypatch):
    from app.services import feishu_permissions
    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager, benefits={'feishu_chat_ids': ['oc_classroom']})
    added = []
    monkeypatch.setattr(feishu_permissions, 'invite_user', lambda recipient: {
        'status': 'already_member', 'user_id': 'ou_student',
    })
    monkeypatch.setattr(feishu_permissions, '_require_active_member', lambda user_id: None)
    monkeypatch.setattr(feishu_permissions, 'add_chat_member', lambda chat_id, user_id: added.append((chat_id, user_id)))
    monkeypatch.setattr(feishu_permissions, 'is_chat_member', lambda chat, user: (chat, user) in added)
    response = client.post(f'/api/admin/users/{uid}/package-purchases', headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    details = client.get(f'/api/admin/users/{uid}/package-purchases/{purchase_id}/benefits', headers=manager).json()
    group_grant = next(grant for grant in details['grants'] if grant['kind'] == 'feishu')
    assert group_grant['status'] == 'granted'
    assert group_grant['target'] == 'oc_classroom'
    assert added == [('oc_classroom', 'ou_student')]


def test_package_chat_invitation_waits_for_org_acceptance_then_adds_user(client, monkeypatch):
    import time
    from app.db import connect
    from app.services import feishu_permissions, package_benefits
    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager, benefits={'feishu_chat_ids': ['oc_classroom']})
    invitations, additions = [], []
    monkeypatch.setattr(feishu_permissions, 'invite_user', lambda recipient: invitations.append(recipient) or {
        'status': 'invited', 'user_id': 'ou_student',
    })
    monkeypatch.setattr(feishu_permissions, '_require_active_member', lambda user_id: (_ for _ in ()).throw(
        feishu_permissions.PendingAcceptance(user_id)))
    monkeypatch.setattr(feishu_permissions, 'add_chat_member', lambda chat_id, user_id: additions.append((chat_id, user_id)))
    monkeypatch.setattr(feishu_permissions, 'is_chat_member', lambda chat, user: (chat, user) in additions)
    response = client.post(f'/api/admin/users/{uid}/package-purchases', headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    grant = client.get(f'/api/admin/users/{uid}/package-purchases/{purchase_id}/benefits', headers=manager).json()['grants'][0]
    assert grant['status'] == 'pending'
    assert '等待用户接受' in grant['error']
    with connect() as db:
        db.execute('UPDATE package_benefit_grants SET updated=? WHERE purchase_id=?', (time.time() - 61, purchase_id))
        db.execute('UPDATE package_feishu_checks SET checked=0,lease_until=0')
    monkeypatch.setattr(feishu_permissions, '_require_active_member', lambda user_id: None)
    assert package_benefits.process_pending_invitations() == 1
    final = client.get(f'/api/admin/users/{uid}/package-purchases/{purchase_id}/benefits', headers=manager).json()['grants'][0]
    assert final['status'] == 'granted'
    assert len(invitations) == 1
    assert additions == [('oc_classroom', 'ou_student')]


def test_manual_feishu_retry_resends_organization_invitation(client, monkeypatch):
    from app.services import feishu_permissions
    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager, benefits={'feishu_chat_ids': ['oc_classroom']})
    invitations = []

    def invite(recipient):
        invitations.append(recipient)
        return {'status': 'invited', 'user_id': 'ou_student'}

    def waiting_for_acceptance(user_id):
        raise feishu_permissions.PendingAcceptance(user_id)

    monkeypatch.setattr(feishu_permissions, 'invite_user', invite)
    monkeypatch.setattr(feishu_permissions, '_require_active_member', waiting_for_acceptance)
    response = client.post(f'/api/admin/users/{uid}/package-purchases', headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    assert len(invitations) == 1

    retry = client.post(
        f'/api/admin/users/{uid}/package-purchases/{purchase_id}/benefits/retry', headers=manager,
    )
    assert retry.status_code == 202, retry.text
    assert len(invitations) == 2


def test_package_accepts_admin_managed_courses_and_rejects_invalid_benefits(client):
    manager, alice, _, _ = setup_accounts(client)
    other_course = create_ready_course(client, manager, '其他管理员课程')
    from app.db import connect
    with connect() as db:
        alice_id = client.get('/api/me', headers=alice).json()['id']
        db.execute('UPDATE live_courses SET owner_id=? WHERE id=?', (alice_id, other_course['id']))
    base = {'name': '套餐', 'price_yuan': '10'}
    response = client.post('/api/admin/service-packages', headers=manager,
                           json={**base, 'benefits': {'course_ids': [other_course['id']]}})
    assert response.status_code == 201, response.text
    for benefits in ({'modules': ['unknown']}, {'gift_points': True}, {'gift_points': -1},
                     {'course_ids': [999999]},
                     {'feishu_resources': [{'url': 'https://evil.example/docx/abc', 'permission': 'view'}]},
                     {'feishu_resources': [{'url': 'https://my.feishu.cn/docx/abc?password=secret', 'permission': 'view'}]},
                     {'feishu_resources': [{'url': 'https://my.feishu.cn/docx/abc', 'permission': 'owner'}]}):
        response = client.post('/api/admin/service-packages', headers=manager, json={**base, 'benefits': benefits})
        assert response.status_code in (403, 422), response.text


def test_feishu_package_only_sends_organization_invite_and_does_not_wait_for_acceptance(client, monkeypatch):
    from app.db import connect
    from app.services import feishu_permissions, package_benefits
    manager, _, _, uid = setup_accounts(client)
    resource = {'url': 'https://my.feishu.cn/drive/folder/Folder123', 'permission': 'edit', 'name': '资料目录'}
    package = create_package(client, manager, benefits={'feishu_resources': [resource]})
    invited = []
    monkeypatch.setattr(feishu_permissions, 'invite_user', lambda recipient: invited.append(recipient) or {'status': 'invited'})
    monkeypatch.setattr(feishu_permissions, 'grant', lambda *args: pytest.fail('document permission must not be granted'))
    response = client.post(f'/api/admin/users/{uid}/package-purchases', headers=manager, json={
        'package_id': package['id'],
        'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000', 'name': '8000'},
    })
    assert response.status_code == 201, response.text
    assert invited == [{'member_type': 'mobile', 'member_id': '13800138000', 'name': '8000'}]
    purchase_id = response.json()['items'][0]['id']
    detail = client.get(f'/api/admin/users/{uid}/package-purchases/{purchase_id}/benefits', headers=manager).json()
    feishu_grants = [item for item in detail['grants'] if item['kind'] == 'feishu']
    assert feishu_grants and all(item['status'] == 'granted' for item in feishu_grants)
    package_benefits.process_pending_invitations()
    assert len(invited) == 1
    with connect() as db:
        assert all(row['status'] == 'granted' for row in db.execute(
            "SELECT status FROM package_benefit_grants WHERE purchase_id=? AND kind='feishu'", (purchase_id,)))


def test_feishu_failures_persist_and_retry_without_repeating_local_rewards(client, monkeypatch):
    from app.services import feishu_permissions
    manager, _, bob, bid = setup_accounts(client)
    resource = {'url': 'https://my.feishu.cn/drive/folder/Folder123', 'permission': 'edit', 'name': '资料目录'}
    package = create_package(client, manager, benefits={'gift_points': 7, 'feishu_resources': [resource]})
    path = f'/api/admin/users/{bid}/package-purchases'
    missing = client.post(path, headers=manager, json={'package_id': package['id']})
    assert missing.status_code == 422
    assert client.get('/api/me', headers=bob).json()['points'] == 0
    invalid = client.post(path, headers=manager, json={'package_id': package['id'],
                          'feishu_recipient': {'member_type': 'mobile', 'member_id': 'not-a-phone'}})
    assert invalid.status_code == 422
    assert client.get('/api/me', headers=bob).json()['points'] == 0
    calls = []
    def unavailable(recipient):
        calls.append(recipient)
        raise feishu_permissions.GrantError('飞书调用身份无分享权限，请配置协作者权限后重试')
    monkeypatch.setattr(feishu_permissions, 'invite_user', unavailable)
    recipient = {'member_type': 'mobile', 'member_id': '13800138000'}
    result = client.post(path, headers=manager, json={'package_id': package['id'], 'feishu_recipient': recipient})
    assert result.status_code == 201, result.text
    pid = result.json()['items'][0]['id']
    endpoint = f'{path}/{pid}/benefits'
    detail = client.get(endpoint, headers=manager).json()
    failed = next(g for g in detail['grants'] if g['kind'] == 'feishu')
    assert failed['status'] == 'failed' and failed['attempts'] == 1
    assert '权限' in failed['error']
    assert calls[0] == recipient
    monkeypatch.setattr(feishu_permissions, 'invite_user', lambda recipient: calls.append(recipient))
    assert client.post(endpoint + '/retry', headers=manager).status_code == 202
    detail = client.get(endpoint, headers=manager).json()
    assert all(g['status'] == 'granted' for g in detail['grants'])
    assert len(calls) == 2
    assert client.get('/api/me', headers=bob).json()['points'] == 7


def test_transient_feishu_failure_retries_automatically_with_backoff(client, monkeypatch):
    import time
    from app.db import connect
    from app.services import feishu_permissions, package_benefits
    manager, _, bob, bid = setup_accounts(client)
    resource = {'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'}
    package = create_package(client, manager, benefits={'gift_points': 5, 'feishu_resources': [resource]})
    calls = []

    def invite(recipient):
        calls.append(recipient)
        raise feishu_permissions.TransientGrantError('临时网络错误')

    monkeypatch.setattr(feishu_permissions, 'invite_user', invite)
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    endpoint = f'/api/admin/users/{bid}/package-purchases/{purchase_id}/benefits'
    waiting = next(grant for grant in client.get(endpoint, headers=manager).json()['grants'] if grant['kind'] == 'feishu')
    assert waiting['status'] == 'failed' and '临时网络错误' in waiting['error']
    assert waiting['attempts'] == 1 and len(calls) == 1
    with connect() as db:
        db.execute('UPDATE package_benefit_grants SET updated=? WHERE purchase_id=?', (time.time() - 61, purchase_id))
        db.execute('UPDATE package_feishu_checks SET checked=0,lease_until=0')

    package_benefits.process_pending_invitations()
    still_waiting = next(grant for grant in client.get(endpoint, headers=manager).json()['grants'] if grant['kind'] == 'feishu')
    assert still_waiting['status'] == 'failed' and still_waiting['attempts'] == 1 and len(calls) == 1
    monkeypatch.setattr(feishu_permissions, 'invite_user', lambda recipient: calls.append(recipient) or {'status': 'invited'})
    assert client.post(endpoint + '/retry', headers=manager).status_code == 202
    granted = next(grant for grant in client.get(endpoint, headers=manager).json()['grants'] if grant['kind'] == 'feishu')
    assert granted['status'] == 'granted' and len(calls) == 2
    assert client.get('/api/me', headers=bob).json()['points'] == 5


def test_scheduler_recovers_expired_processing_grant_lease(client, monkeypatch):
    import time
    from app.db import connect
    from app.services import feishu_permissions, package_benefits
    manager, _, _, bid = setup_accounts(client)
    resource = {'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'}
    package = create_package(client, manager, benefits={'feishu_resources': [resource]})
    calls = []
    monkeypatch.setattr(feishu_permissions, 'invite_user', lambda *args: calls.append(args))
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    with connect() as db:
        db.execute("UPDATE package_benefit_grants SET status='processing',lease_until=? WHERE purchase_id=?",
                   (time.time() - 1, purchase_id))

    package_benefits.process_pending_invitations()
    detail = client.get(f'/api/admin/users/{bid}/package-purchases/{purchase_id}/benefits', headers=manager).json()
    assert detail['grants'][0]['status'] == 'processing' and len(calls) == 1


def test_oauth_reconnect_requeues_grants_blocked_by_old_identity(client):
    import time
    from app.db import connect
    from app.services import package_benefits
    manager, _, _, bid = setup_accounts(client)
    resource = {'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'}
    package = create_package(client, manager, benefits={'feishu_resources': [resource]})
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    with connect() as db:
        db.execute("UPDATE package_benefit_grants SET status='failed',error=? WHERE purchase_id=? AND kind='feishu'",
                   ('调用身份无权管理该资源；请重新授权', purchase_id))

    assert package_benefits.requeue_oauth_failed_grants() == 0
    with connect() as db:
        grant = db.execute('SELECT status,error,lease_until,updated FROM package_benefit_grants WHERE purchase_id=? AND kind=?',
                           (purchase_id, 'feishu')).fetchone()
    assert grant['status'] == 'failed'
    assert grant['error'] == '调用身份无权管理该资源；请重新授权'
    assert grant['lease_until'] == 0 and grant['updated'] <= time.time()


def test_organization_invitation_finishes_package_benefit_without_document_or_acceptance_checks(client, monkeypatch):
    from app.services import feishu_permissions
    manager, _, _, bid = setup_accounts(client)
    resource = {'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'}
    package = create_package(client, manager, benefits={'feishu_resources': [resource]})
    calls = []
    monkeypatch.setattr(feishu_permissions, 'invite_user', lambda recipient: calls.append(recipient) or {'status': 'invited'})
    monkeypatch.setattr(feishu_permissions, 'grant', lambda *args: pytest.fail('document permission must not be granted'))
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'],
        'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000', 'name': '李同学'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    endpoint = f'/api/admin/users/{bid}/package-purchases/{purchase_id}/benefits'
    completed = client.get(endpoint, headers=manager).json()['grants'][0]
    assert completed['status'] == 'granted', completed
    assert completed['payload']['invitation_status'] == 'invited'
    assert calls == [{'member_type': 'mobile', 'member_id': '13800138000', 'name': '李同学'}]


def test_invitation_retry_never_checks_acceptance_or_document_grants(client, monkeypatch):
    from app.services import feishu_permissions, package_benefits
    calls = []
    monkeypatch.setattr(feishu_permissions, 'invite_user', lambda recipient: calls.append(recipient))
    manager, _, _, bid = setup_accounts(client)
    resource = {'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'}
    package = create_package(client, manager, benefits={'feishu_resources': [resource]})
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    package_benefits.process_pending_invitations()
    assert len(calls) == 1


def test_one_invitation_is_reused_for_every_feishu_resource_in_a_package(client, monkeypatch):
    from app.services import feishu_permissions
    from app.db import connect
    import json
    manager, _, _, bid = setup_accounts(client)
    resources = [
        {'url': 'https://my.feishu.cn/docx/FirstDoc', 'permission': 'view'},
        {'url': 'https://my.feishu.cn/docx/SecondDoc', 'permission': 'view'},
    ]
    package = create_package(client, manager, benefits={'feishu_resources': resources})
    calls = []

    def invite_once(recipient):
        calls.append(recipient.copy())
        return {'status': 'invited'}

    monkeypatch.setattr(feishu_permissions, 'invite_user', invite_once)
    monkeypatch.setattr(feishu_permissions, 'grant', lambda *args: pytest.fail('document permission must not be granted'))
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'],
        'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000', 'name': '李同学'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    endpoint = f'/api/admin/users/{bid}/package-purchases/{purchase_id}/benefits'
    grants = client.get(endpoint, headers=manager).json()['grants']
    assert [grant['status'] for grant in grants] == ['granted', 'granted']
    with connect() as db:
        recipients = [json.loads(row['payload'])['recipient'] for row in db.execute(
            "SELECT payload FROM package_benefit_grants WHERE purchase_id=? AND kind='feishu' ORDER BY id",
            (purchase_id,))]
        statuses = [json.loads(row['payload']).get('invitation_status') for row in db.execute(
            "SELECT payload FROM package_benefit_grants WHERE purchase_id=? AND kind='feishu' ORDER BY id", (purchase_id,))]
    assert statuses == ['invited', 'invited']
    assert len(calls) == 1


def test_worker_reconciles_legacy_reregistered_purchase_and_membership(client, monkeypatch):
    import time
    from app.db import connect
    from app.services import feishu_permissions as feishu, package_benefits
    manager, _, bob, uid = setup_accounts(client)
    package = create_package(client, manager, benefits={
        'gift_points': 7, 'feishu_resources': [{'url': 'https://my.feishu.cn/docx/Legacy123'}],
    })
    additions, members = [], set()
    monkeypatch.setattr(feishu, 'invite_user', lambda recipient: {'status': 'already_member', 'user_id': 'ou_student'})
    monkeypatch.setattr(feishu, '_require_active_member', lambda user: None)
    monkeypatch.setattr(feishu, 'is_chat_member', lambda chat, user: (chat, user) in members, raising=False)
    def add(chat, user):
        additions.append((chat, user))
        members.add((chat, user))
    monkeypatch.setattr(feishu, 'add_chat_member', add)
    base = f'/api/admin/users/{uid}/package-purchases'
    purchase = client.post(base, headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    }).json()['items'][0]['id']
    client.delete(f'{base}/{purchase}', headers=manager)
    readd = client.post(base, headers=manager, json={'package_id': package['id']})
    current = readd.json()['items'][0]['id']
    endpoint = f'{base}/{current}/benefits'
    assert package_benefits.process_pending_invitations() == 1
    assert client.get(endpoint, headers=manager).json()['feishu']['configuration_required']
    client.patch(f"/api/admin/service-packages/{package['id']}", headers=manager,
                 json={'benefits': {'gift_points': 99, 'feishu_chat_ids': ['oc_classroom']}})
    def tick():
        with connect() as db:
            db.execute('UPDATE package_feishu_checks SET checked=?,lease_until=0', (time.time()-61,))
        return package_benefits.process_pending_invitations()
    assert tick() == 1
    final = client.get(endpoint, headers=manager).json()
    assert final['source_purchase_id'] == current
    assert final['benefits']['gift_points'] == 7
    assert final['feishu']['missing_chat_ids'] == []
    grants = [g for g in final['grants'] if g['kind'] == 'feishu' and g['payload'].get('chat_id')]
    assert len(grants) == 1 and grants[0]['status'] == 'granted'
    assert tick() == 1
    assert additions == [('oc_classroom', 'ou_student')]
    members.clear()  # A previously granted member has left the required chat.
    assert tick() == 1
    assert additions == [('oc_classroom', 'ou_student')] * 2
    assert client.get('/api/me', headers=bob).json()['points'] == 7
    client.delete(f'{base}/{current}', headers=manager)
    assert tick() == 0


def test_worker_retries_failed_group_jobs_but_does_not_confirm_unverified_membership(client, monkeypatch):
    import time
    from app.db import connect
    from app.services import feishu_permissions as feishu, package_benefits
    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager, benefits={'feishu_chat_ids': ['oc_classroom']})
    monkeypatch.setattr(feishu, 'invite_user', lambda recipient: {'status': 'already_member', 'user_id': 'ou_student'})
    monkeypatch.setattr(feishu, '_require_active_member', lambda user: None)
    monkeypatch.setattr(feishu, 'is_chat_member', lambda chat, user: False, raising=False)
    def fail(chat, user):
        raise feishu.GrantError('机器人缺少群成员管理权限')
    monkeypatch.setattr(feishu, 'add_chat_member', fail)
    base = f'/api/admin/users/{uid}/package-purchases'
    purchase = client.post(base, headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    }).json()['items'][0]['id']
    endpoint = f'{base}/{purchase}/benefits'
    assert client.get(endpoint, headers=manager).json()['grants'][0]['status'] == 'failed'
    monkeypatch.setattr(feishu, 'add_chat_member', lambda chat, user: None)
    with connect() as db:
        db.execute('UPDATE package_benefit_grants SET updated=?', (time.time()-61,))
    package_benefits.process_pending_invitations()
    grant = client.get(endpoint, headers=manager).json()['grants'][0]
    assert grant['status'] == 'pending'
    assert '核实' in grant['error']
    monkeypatch.setattr(feishu, 'is_chat_member', lambda chat, user: True)
    with connect() as db:
        db.execute('UPDATE package_feishu_checks SET checked=?,lease_until=0', (time.time()-61,))
    package_benefits.process_pending_invitations()
    assert client.get(endpoint, headers=manager).json()['grants'][0]['status'] == 'granted'
