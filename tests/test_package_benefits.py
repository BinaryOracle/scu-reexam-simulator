"""Package benefits use purchase snapshots and grant local access only once."""
from test_system import client, login
from test_service_packages import setup_accounts, create_package
from test_course_access import paid_course
from test_course_learning import create_ready_course


def test_purchase_opens_modules_awards_points_and_enrolls_courses_once(client):
    from app.db import connect
    manager, alice, bob, bid = setup_accounts(client)
    paid = paid_course(client, manager)
    private = create_ready_course(client, manager, '套餐私域课程', access_mode='roster', member_ids=[])
    with connect() as db:
        db.execute('UPDATE users SET can_training=0,can_coding=0,can_practice=0,can_interview=0,can_exam=0 WHERE id=?', (bid,))
    benefits = {'modules': ['training', 'coding', 'interview', 'exam'], 'gift_points': 21,
                'course_ids': [paid['id'], private['id']], 'feishu_resources': []}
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
    assert client.post(path, headers=manager, json={'package_id': package['id']}).status_code == 201
    assert client.get('/api/me', headers=bob).json()['points'] == 21


def test_package_rejects_unowned_courses_and_bad_resources(client):
    manager, alice, _, _ = setup_accounts(client)
    other_course = create_ready_course(client, manager, '其他管理员课程')
    from app.db import connect
    with connect() as db:
        alice_id = client.get('/api/me', headers=alice).json()['id']
        db.execute('UPDATE live_courses SET owner_id=? WHERE id=?', (alice_id, other_course['id']))
    base = {'name': '套餐', 'price_yuan': '10'}
    for benefits in ({'modules': ['unknown']}, {'gift_points': True}, {'gift_points': -1},
                     {'course_ids': [999999]}, {'course_ids': [other_course['id']]},
                     {'feishu_resources': [{'url': 'https://evil.example/docx/abc', 'permission': 'view'}]},
                     {'feishu_resources': [{'url': 'https://my.feishu.cn/docx/abc?password=secret', 'permission': 'view'}]},
                     {'feishu_resources': [{'url': 'https://my.feishu.cn/docx/abc', 'permission': 'owner'}]}):
        response = client.post('/api/admin/service-packages', headers=manager, json={**base, 'benefits': benefits})
        assert response.status_code in (403, 422), response.text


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
    def unavailable(resource, recipient):
        calls.append((resource, recipient))
        raise feishu_permissions.GrantError('飞书调用身份无分享权限，请配置协作者权限后重试')
    monkeypatch.setattr(feishu_permissions, 'grant', unavailable)
    recipient = {'member_type': 'mobile', 'member_id': '13800138000'}
    result = client.post(path, headers=manager, json={'package_id': package['id'], 'feishu_recipient': recipient})
    assert result.status_code == 201, result.text
    pid = result.json()['items'][0]['id']
    endpoint = f'{path}/{pid}/benefits'
    detail = client.get(endpoint, headers=manager).json()
    failed = next(g for g in detail['grants'] if g['kind'] == 'feishu')
    assert failed['status'] == 'failed' and failed['attempts'] == 1
    assert '分享权限' in failed['error']
    assert calls[0][1] == recipient
    monkeypatch.setattr(feishu_permissions, 'grant', lambda resource, recipient: calls.append((resource, recipient)))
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

    def grant(resource, recipient):
        calls.append((resource, recipient))
        if len(calls) == 1:
            raise feishu_permissions.TransientGrantError('临时网络错误')

    monkeypatch.setattr(feishu_permissions, 'grant', grant)
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'email', 'member_id': 'student@example.com'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    endpoint = f'/api/admin/users/{bid}/package-purchases/{purchase_id}/benefits'
    waiting = next(grant for grant in client.get(endpoint, headers=manager).json()['grants'] if grant['kind'] == 'feishu')
    assert waiting['status'] == 'pending' and waiting['error'].startswith(package_benefits.AUTO_RETRY_PREFIX)
    assert waiting['attempts'] == 1 and len(calls) == 1
    with connect() as db:
        db.execute('UPDATE package_benefit_grants SET updated=? WHERE purchase_id=?', (time.time() - 61, purchase_id))

    package_benefits.process_pending_invitations()
    granted = next(grant for grant in client.get(endpoint, headers=manager).json()['grants'] if grant['kind'] == 'feishu')
    assert granted['status'] == 'granted' and granted['attempts'] == 2 and len(calls) == 2
    assert client.get('/api/me', headers=bob).json()['points'] == 5


def test_scheduler_recovers_expired_processing_grant_lease(client, monkeypatch):
    import time
    from app.db import connect
    from app.services import feishu_permissions, package_benefits
    manager, _, _, bid = setup_accounts(client)
    resource = {'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'}
    package = create_package(client, manager, benefits={'feishu_resources': [resource]})
    calls = []
    monkeypatch.setattr(feishu_permissions, 'grant', lambda *args: calls.append(args))
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'email', 'member_id': 'student@example.com'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    with connect() as db:
        db.execute("UPDATE package_benefit_grants SET status='processing',lease_until=? WHERE purchase_id=?",
                   (time.time() - 1, purchase_id))

    package_benefits.process_pending_invitations()
    detail = client.get(f'/api/admin/users/{bid}/package-purchases/{purchase_id}/benefits', headers=manager).json()
    assert detail['grants'][0]['status'] == 'granted' and len(calls) == 2


def test_oauth_reconnect_requeues_grants_blocked_by_old_identity(client):
    import time
    from app.db import connect
    from app.services import package_benefits
    manager, _, _, bid = setup_accounts(client)
    resource = {'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'}
    package = create_package(client, manager, benefits={'feishu_resources': [resource]})
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'email', 'member_id': 'student@example.com'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    with connect() as db:
        db.execute("UPDATE package_benefit_grants SET status='failed',error=? WHERE purchase_id=? AND kind='feishu'",
                   ('调用身份无权管理该资源；请重新授权', purchase_id))

    assert package_benefits.requeue_oauth_failed_grants() == 1
    with connect() as db:
        grant = db.execute('SELECT status,error,lease_until,updated FROM package_benefit_grants WHERE purchase_id=? AND kind=?',
                           (purchase_id, 'feishu')).fetchone()
    assert grant['status'] == 'pending'
    assert '正在自动重试' in grant['error']
    assert grant['lease_until'] == 0 and grant['updated'] <= time.time()


def test_invitation_waits_for_acceptance_then_records_group_inherited_access(client, monkeypatch):
    import httpx
    from app.services import feishu_permissions
    from app.services import feishu_oauth
    from app.db import connect
    manager, _, _, bid = setup_accounts(client)
    resource = {'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'}
    package = create_package(client, manager, benefits={'feishu_resources': [resource]})
    real_grant = feishu_permissions.grant
    def wait_for_acceptance(resource, recipient):
        raise feishu_permissions.PendingAcceptance('ou_student')
    monkeypatch.setattr(feishu_permissions, 'grant', wait_for_acceptance)
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'],
        'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000', 'name': '李同学'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    endpoint = f'/api/admin/users/{bid}/package-purchases/{purchase_id}/benefits'
    waiting = client.get(endpoint, headers=manager).json()['grants'][0]
    assert waiting['status'] == 'pending'
    assert '等待用户接受' in waiting['error']
    with connect() as db:
        payload = db.execute('SELECT payload FROM package_benefit_grants WHERE purchase_id=?', (purchase_id,)).fetchone()
        import json
        assert json.loads(payload['payload'])['recipient']['invited_user_id'] == 'ou_student'

    calls = []
    monkeypatch.setattr(feishu_permissions, '_application_token', lambda: 'tenant-token')
    client_factory = httpx.Client
    def handle(request):
        calls.append(request)
        if request.method == 'GET':
            assert request.url.path == '/open-apis/contact/v3/users/ou_student'
            assert request.headers['Authorization'] == 'Bearer tenant-token'
            return httpx.Response(200, json={'code': 0, 'data': {'user': {'status': {'is_activated': True}}}})
        raise AssertionError('accepted organization members must use group-inherited access')
    monkeypatch.setattr(feishu_permissions, '_client', lambda: client_factory(transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(feishu_permissions, 'grant', real_grant)
    feishu_oauth.maintain()
    completed = client.get(endpoint, headers=manager).json()['grants'][0]
    assert completed['status'] == 'granted', completed
    assert [request.url.path for request in calls] == ['/open-apis/contact/v3/users/ou_student']


def test_unaccepted_invitation_stops_polling_after_one_hour(client, monkeypatch):
    import json
    import time
    from app.db import connect
    from app.services import feishu_permissions, package_benefits
    manager, _, _, bid = setup_accounts(client)
    resource = {'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'}
    package = create_package(client, manager, benefits={'feishu_resources': [resource]})
    monkeypatch.setattr(feishu_permissions, 'grant', lambda *args: (_ for _ in ()).throw(
        feishu_permissions.PendingAcceptance('ou_student')))
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'], 'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    with connect() as db:
        db.execute('''UPDATE package_benefit_grants SET payload=?,updated=? WHERE purchase_id=? AND kind='feishu' ''',
                   (json.dumps({'resource': resource, 'recipient': {'member_type': 'mobile', 'member_id': '13800138000',
                     'invited_user_id': 'ou_student', 'invitation_sent_at': time.time() - 3601}}),
                    time.time() - 3601, purchase_id))

    package_benefits.process_pending_invitations()
    grant = client.get(f'/api/admin/users/{bid}/package-purchases/{purchase_id}/benefits', headers=manager).json()['grants'][0]
    assert grant['status'] == 'failed'
    assert '一小时' in grant['error']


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

    def invite_once(resource, recipient):
        calls.append((resource['url'], recipient.copy()))
        if resource['url'] == resources[0]['url']:
            raise feishu_permissions.PendingAcceptance('ou_student')
        assert recipient.get('invited_user_id') == 'ou_student'
        raise feishu_permissions.PendingAcceptance('ou_student')

    monkeypatch.setattr(feishu_permissions, 'grant', invite_once)
    response = client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={
        'package_id': package['id'],
        'feishu_recipient': {'member_type': 'mobile', 'member_id': '13800138000', 'name': '李同学'},
    })
    assert response.status_code == 201, response.text
    purchase_id = response.json()['items'][0]['id']
    endpoint = f'/api/admin/users/{bid}/package-purchases/{purchase_id}/benefits'
    grants = client.get(endpoint, headers=manager).json()['grants']
    assert [grant['status'] for grant in grants] == ['pending', 'pending']
    with connect() as db:
        recipients = [json.loads(row['payload'])['recipient'] for row in db.execute(
            "SELECT payload FROM package_benefit_grants WHERE purchase_id=? AND kind='feishu' ORDER BY id",
            (purchase_id,))]
    assert [recipient.get('invited_user_id') for recipient in recipients] == ['ou_student', 'ou_student']
    assert len(calls) == 2
