"""Rebate requests use server purchase snapshots and never settle or transfer funds."""
import smtplib

import pytest
from test_system import client, login
from test_service_packages import setup_accounts, create_package


def prepare(client):
    manager, alice, bob, bid = setup_accounts(client)
    package = create_package(client, manager, name='专业课辅导', price_yuan='799')
    assert client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager,
                       json={'package_id': package['id']}).status_code == 201
    return manager, alice, bob, bid, package


def submit(client, actor, bid, **changes):
    return client.post(f'/api/profile/referrals/{bid}/rebate-request', headers=actor,
                       json={'contact_type': 'wechat', 'contact': 'my_wechat', **changes})


def test_request_emails_pending_purchase_breakdown_without_settling(client, monkeypatch):
    from app.services import email_auth
    messages = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: messages.append(kwargs))
    manager, alice, bob, bid, package = prepare(client)
    second = create_package(client, manager, name='全程督学', price_yuan='2888', rebate_percent='7.25')
    client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={'package_id': second['id']})
    path = f'/api/profile/referrals/{bid}/rebate-request'
    preview = client.get(path, headers=alice)
    assert preview.status_code == 200 and preview.headers['cache-control'] == 'no-store'
    assert preview.json()['amount_fen'] == 24933  # 39.95 + 209.38
    result = submit(client, alice, bid)
    assert result.status_code == 201, result.text
    assert result.json()['amount_fen'] == 24933
    assert len(messages) == 1
    mail = messages[0]
    assert mail['recipient'] == '3076679680@qq.com'
    assert all(value in mail['body'] for value in ('alice', 'bob', 'my_wechat', '专业课辅导',
                                                   '全程督学', '39.95', '209.38', '249.33', '7.25%'))
    assert '申请返利兑换' in mail['subject']
    receipt = client.get(path, headers=alice).json()['request']
    assert receipt['mail_status'] == 'sent'
    assert receipt['wechat_id'] == 'my_wechat' and receipt['wechat_mobile'] == ''
    assert submit(client, alice, bid).status_code == 200
    assert len(messages) == 1
    assert submit(client, alice, bid, contact='changed').status_code == 200
    assert len(messages) == 2 and '更新了返利申请联系方式' in messages[-1]['body']
    assert client.get('/api/profile/referrals', headers=alice).json()['items'][0]['rebate_status'] == 'pending'
    # Only new, unsettled purchases are included in a subsequent request.
    client.patch(f'/api/admin/users/{bid}/rebate', headers=manager, json={'redeemed': True})
    third = create_package(client, manager, name='新增辅导', price_yuan='100')
    client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={'package_id': third['id']})
    assert submit(client, alice, bid).json()['amount_fen'] == 500
    assert '新增辅导' in messages[-1]['body'] and '全程督学' not in messages[-1]['body']


def test_existing_rebate_request_can_update_contact_and_notify_as_update(client, monkeypatch):
    from app.services import email_auth
    messages = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: messages.append(kwargs))
    manager, alice, _, bid, _ = prepare(client)
    path = f'/api/profile/referrals/{bid}/rebate-request'
    created = submit(client, alice, bid)
    assert created.status_code == 201
    assert len(messages) == 1
    updated = submit(client, alice, bid, contact='new_wechat')
    assert updated.status_code == 200, updated.text
    assert len(messages) == 2
    assert '新的返利申请' not in messages[-1]['subject']
    assert '更新了返利申请联系方式' in messages[-1]['body']
    assert 'new_wechat' in messages[-1]['body']
    assert updated.json()['contact'] == 'new_wechat'
    assert client.get(path, headers=alice).json()['request']['contact'] == 'new_wechat'


def test_unchanged_rebate_contact_is_noop_without_duplicate_email(client, monkeypatch):
    from app.services import email_auth
    messages = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: messages.append(kwargs))
    _, alice, _, bid, _ = prepare(client)
    first = submit(client, alice, bid)
    assert first.status_code == 201
    same = submit(client, alice, bid)
    assert same.status_code == 200
    assert len(messages) == 1


def test_only_inviter_can_request_and_only_positive_pending_rebates_qualify(client):
    manager, alice, bob, bid, package = prepare(client)
    path = f'/api/profile/referrals/{bid}/rebate-request'
    assert client.get(path).status_code == 401
    for actor in (bob, manager):
        assert client.get(path, headers=actor).status_code == 404
        assert submit(client, actor, bid).status_code == 404
    client.patch(f'/api/admin/users/{bid}/rebate', headers=manager, json={'redeemed': True})
    assert submit(client, alice, bid).status_code == 409
    assert client.get(path, headers=alice).status_code == 409
    empty = create_package(client, manager, price_yuan='0')
    client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={'package_id': empty['id']})
    assert submit(client, alice, bid).status_code == 409


@pytest.mark.parametrize('changes', [
    {'contact': 'bad\nheader'}, {'contact': '   '}, {'contact_type': 'phone', 'contact': '123'},
    {'contact_type': 'email'}, {'amount_fen': 999999}, {'packages': []}, {'redeemed': True},
])
def test_contact_validation_and_server_owned_amounts(client, changes):
    _, alice, _, bid, _ = prepare(client)
    assert submit(client, alice, bid, **changes).status_code == 422


def test_failed_mail_stays_saved_and_can_be_retried_without_duplicate_requests(client, monkeypatch):
    from app.db import connect
    from app.services import email_auth
    calls = []
    def fail(**kwargs):
        calls.append(kwargs)
        raise smtplib.SMTPException('private SMTP detail')
    monkeypatch.setattr(email_auth, 'send_notification', fail)
    _, alice, _, bid, _ = prepare(client)
    response = submit(client, alice, bid)
    assert response.status_code == 201
    iid = response.json()['id']
    path = f'/api/profile/referrals/{bid}/rebate-request'
    receipt = client.get(path, headers=alice).json()['request']
    assert receipt['mail_status'] == 'failed' and 'private SMTP' not in str(receipt)
    assert submit(client, alice, bid).status_code == 429
    with connect() as db:
        db.execute('UPDATE rebate_requests SET queued_at=0 WHERE id=?', (iid,))
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: calls.append(kwargs))
    assert submit(client, alice, bid).status_code == 200
    assert client.get(path, headers=alice).json()['request']['mail_status'] == 'sent'
    assert calls[0]['message_id'] == calls[1]['message_id']
    with connect() as db:
        assert db.execute('SELECT COUNT(*) FROM rebate_requests').fetchone()[0] == 1


def test_admin_rebate_request_list_searches_and_deletes(client, monkeypatch):
    from app.db import connect
    from app.services import email_auth
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: None)
    manager, alice, _, bid, _ = prepare(client)
    created = submit(client, alice, bid, contact='rebate_wechat')
    assert created.status_code == 201
    request_id = created.json()['id']
    path = '/api/admin/rebate-requests'
    assert client.get(path).status_code == 401
    assert client.get(path, headers=alice).status_code == 403
    listed = client.get(path, headers=manager)
    assert listed.status_code == 200, listed.text
    assert listed.json()['total'] == 1
    row = listed.json()['items'][0]
    assert row['id'] == request_id and row['username'] == 'alice'
    assert row['referred_username'] == 'bob' and row['contact'] == 'rebate_wechat'
    assert row['amount_fen'] == 3995 and row['details'][0]['package_name'] == '专业课辅导'
    assert client.get(f'{path}?q=rebate_wechat', headers=manager).json()['total'] == 1
    assert client.get(f'{path}?q=missing', headers=manager).json()['total'] == 0

    with connect() as db:
        db.execute("UPDATE rebate_requests SET mail_status='processing',lease_until=9999999999 WHERE id=?",
                   (request_id,))
    assert client.delete(f'{path}/{request_id}', headers=manager).status_code == 409
    with connect() as db:
        db.execute("UPDATE rebate_requests SET mail_status='sent',lease_until=0 WHERE id=?", (request_id,))
    assert client.delete(f'{path}/{request_id}', headers=alice).status_code == 403
    assert client.delete(f'{path}/{request_id}', headers=manager).status_code == 204
    assert client.get(path, headers=manager).json()['total'] == 0
    assert client.delete(f'{path}/{request_id}', headers=manager).status_code == 404


def test_schema_upgrade_and_backup_keep_rebate_requests(client, monkeypatch):
    from app.db import connect, initialize
    from app.services import email_auth
    from test_backups import export, restore, root
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: None)
    _, alice, _, bid, _ = prepare(client)
    iid = submit(client, alice, bid).json()['id']
    with connect() as db:
        db.execute('PRAGMA user_version=51')
    initialize()
    owner = root(client)
    archive = export(client, owner, ['credits'])
    with connect() as db:
        db.execute('DELETE FROM rebate_requests')
    response = restore(client, owner, archive)
    assert response.status_code == 200, response.text
    with connect() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 59
        assert db.execute('SELECT contact FROM rebate_requests WHERE id=?', (iid,)).fetchone()[0] == 'my_wechat'


def test_rebate_request_saves_both_contacts_and_newest_request_updates_user_profile(client, monkeypatch):
    from app.db import connect
    from app.services import email_auth
    messages = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: messages.append(kwargs))
    manager, alice, _, bid, _ = prepare(client)
    uid = client.get('/api/me', headers=alice).json()['id']
    package = create_package(client, manager, name='新购买套餐', price_yuan='100')
    purchase_interest = client.post('/api/package-interests', headers=alice, json={
        'package_id': package['id'], 'contact_type': 'wechat', 'contact': 'older-wx',
        'wechat_id': 'older-wx', 'wechat_mobile': '13800138001', 'feishu_mobile': '13800138002'})
    assert purchase_interest.status_code == 201, purchase_interest.text
    client.post(f'/api/admin/users/{bid}/package-purchases', headers=manager, json={'package_id': package['id']})
    path = f'/api/profile/referrals/{bid}/rebate-request'
    response = client.post(path, headers=alice, json={'wechat_id': 'alice-wx', 'wechat_mobile': '13800138000'})
    assert response.status_code == 201, response.text
    assert response.json()['wechat_id'] == 'alice-wx'
    assert response.json()['wechat_mobile'] == '13800138000'
    with connect() as db:
        profile = db.execute('SELECT wechat_id,wechat_mobile,wechat_last_updated,wechat_id_source,wechat_mobile_source FROM users WHERE id=?', (uid,)).fetchone()
        assert tuple(profile) == ('alice-wx', '13800138000', 'wechat_id,wechat_mobile', '返利请求', '返利请求')
    listed = client.get('/api/admin/rebate-requests', headers=manager).json()['items'][0]
    assert listed['wechat_id'] == 'alice-wx' and listed['wechat_mobile'] == '13800138000'
    assert '微信号：alice-wx' in messages[-1]['body'] and '微信手机号：13800138000' in messages[-1]['body']
    interests = client.get('/api/admin/package-interests', headers=manager).json()['items'][0]
    assert interests['wechat_id'] == 'older-wx' and interests['wechat_mobile'] == '13800138001'
    account = next(row for row in client.get('/api/admin/users', headers=manager).json() if row['id'] == uid)
    assert (account['wechat_id'], account['wechat_mobile'], account['wechat_last_updated']) == (
        'alice-wx', '13800138000', 'wechat_id,wechat_mobile')
