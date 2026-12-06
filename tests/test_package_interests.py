"""Purchase enquiries persist independently of purchases; SMTP stays mocked."""
import smtplib
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_system import client, login
from test_service_packages import create_package
from test_email_auth import email_client


def submit(client, user, pid, contact='13800138001', contact_type='phone', feishu_mobile='13800138000'):
    return client.post('/api/package-interests', headers=user, json={
        'package_id': pid, 'contact_type': contact_type, 'contact': contact,
        'feishu_mobile': feishu_mobile})


def test_package_interest_requires_and_saves_feishu_mobile(client, monkeypatch):
    from app.db import connect
    from app.services import email_auth
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: None)
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    response = client.post('/api/package-interests', headers=alice, json={
        'package_id': package['id'], 'contact_type': 'phone', 'contact': '+8613800138001',
        'feishu_mobile': '+8613800138000'})
    assert response.status_code == 201, response.text
    assert response.json()['contact_type'] == 'phone'
    assert response.json()['contact'] == '+8613800138001'
    assert response.json()['wechat_id'] == ''
    assert response.json()['wechat_mobile'] == '+8613800138001'
    with connect() as db:
        assert tuple(db.execute('SELECT wechat_id,wechat_mobile FROM users WHERE username=?', ('alice',)).fetchone()) == ('', '+8613800138001')
    assert client.get('/api/me', headers=alice).json()['feishu_mobile'] == '+8613800138000'
    with connect() as db:
        assert db.execute('SELECT wechat_contact FROM users WHERE username=?', ('alice',)).fetchone()[0] == '+8613800138001'
    catalog = client.get('/api/service-packages', headers=alice).json()
    assert catalog[0]['feishu_mobile'] == '+8613800138000'
    assert client.post('/api/package-interests', headers=alice,
        json={'package_id': package['id'], 'contact_type': 'wechat', 'contact': 'alice_wechat',
              'feishu_mobile': 'not-a-phone'}).status_code == 422
    assert client.post('/api/package-interests', headers=alice,
        json={'package_id': package['id'], 'feishu_mobile': '13800138002'}).status_code == 422
    assert client.post('/api/package-interests', headers=alice,
        json={'package_id': package['id'], 'contact_type': 'wechat', 'contact': 'alice_wechat'}).status_code == 422
    with connect() as db:
        assert db.execute('SELECT COUNT(*) FROM package_interests WHERE user_id=?',
            (client.get('/api/me', headers=alice).json()['id'],)).fetchone()[0] == 1


def test_existing_wechat_interest_can_be_updated_to_feishu_mobile(client):
    from app.db import connect
    from app.services import package_interests
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    uid = client.get('/api/me', headers=alice).json()['id']
    with connect() as db:
        package_interests.create(db, uid, package['id'], 'wechat', 'legacy_wechat')
    response = client.post('/api/package-interests', headers=alice, json={
        'package_id': package['id'], 'contact_type': 'wechat', 'contact': 'new_wechat',
        'feishu_mobile': '13800138000'})
    assert response.status_code == 200
    assert response.json()['contact_type'] == 'wechat'
    assert response.json()['contact'] == 'new_wechat'
    assert client.get('/api/me', headers=alice).json()['feishu_mobile'] == '13800138000'
    with connect() as db:
        assert db.execute('SELECT wechat_contact FROM users WHERE id=?', (uid,)).fetchone()[0] == 'new_wechat'


def test_updated_package_contact_sends_a_fresh_notification(client, monkeypatch):
    from app.services import email_auth
    sent = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: sent.append(kwargs))
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    first = submit(client, alice, package['id'], contact='alice_old', contact_type='wechat')
    assert first.status_code == 201
    assert len(sent) == 1

    updated = submit(client, alice, package['id'], contact='alice_new', contact_type='wechat',
                     feishu_mobile='13800138002')
    assert updated.status_code == 200
    assert len(sent) == 2
    assert '微信号：alice_new' in sent[-1]['body']
    assert '飞书手机号：13800138002' in sent[-1]['body']
    assert '更新了购买意向中的联系方式' in sent[-1]['body']
    assert '新的套餐购买意向' not in sent[-1]['subject']


def test_unchanged_package_contact_does_not_send_an_update_notification(client, monkeypatch):
    from app.services import email_auth
    sent = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: sent.append(kwargs))
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    payload = {'package_id': package['id'], 'contact_type': 'wechat', 'contact': 'alice_wechat',
               'feishu_mobile': '13800138001'}
    assert client.post('/api/package-interests', headers=alice, json=payload).status_code == 201
    response = client.post('/api/package-interests', headers=alice, json=payload)
    assert response.status_code == 200
    assert response.json()['contact'] == 'alice_wechat'
    assert len(sent) == 1


def test_public_catalog_only_exposes_enabled_package_content(client):
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    create_package(client, manager, enabled=False)
    assert client.get('/api/service-packages').status_code == 401
    response = client.get('/api/service-packages', headers=alice)
    assert response.status_code == 200
    items = response.json()
    assert len(items) == 1 and items[0]['id'] == package['id']
    assert set(items[0]) == {'id', 'name', 'price_fen', 'rebate_basis_points', 'feishu_mobile', 'wechat_contact', 'wechat_id', 'wechat_mobile', 'description_html', 'interest'}
    assert items[0]['rebate_basis_points'] == package['rebate_basis_points']
    assert '<strong>重点训练</strong>' in items[0]['description_html']
    assert items[0]['interest'] is None


@pytest.mark.parametrize('percent,basis_points', [('0', 0), ('7.25', 725), ('100', 10000)])
def test_catalog_reflects_current_package_rebate(client, percent, basis_points):
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    response = client.patch(f'/api/admin/service-packages/{package["id"]}', headers=manager,
                           json={'rebate_percent': percent})
    assert response.status_code == 200, response.text
    assert client.get('/api/service-packages', headers=alice).json()[0]['rebate_basis_points'] == basis_points


def test_interest_email_snapshot_duplicates_and_no_grants(client, monkeypatch):
    from app.db import connect
    from app.services import email_auth
    messages = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: messages.append(kwargs))
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    response = submit(client, alice, package['id'])
    assert response.status_code == 201, response.text
    iid = response.json()['id']
    assert response.json()['contact'] == '13800138001'
    assert len(messages) == 1
    assert messages[0]['recipient'] == '3076679680@qq.com'
    assert all(value in messages[0]['body'] for value in ('alice', '微信号：未填写', '微信手机号：13800138001',
        '飞书手机号：13800138000', package['name'], '99.99'))
    assert client.get('/api/me', headers=alice).json()['feishu_mobile'] == '13800138000'
    with connect() as db:
        assert db.execute('SELECT COUNT(*) FROM service_package_purchases').fetchone()[0] == 0
    assert submit(client, alice, package['id']).status_code == 200
    assert submit(client, alice, package['id'], contact='13800138002', feishu_mobile='13800138001').status_code == 200
    assert len(messages) == 2
    assert '微信手机号：13800138002' in messages[-1]['body']
    assert '飞书手机号：13800138001' in messages[-1]['body']
    assert client.get('/api/me', headers=alice).json()['feishu_mobile'] == '13800138001'
    account = next(user for user in client.get('/api/admin/users', headers=manager).json()
                   if user['username'] == 'alice')
    assert account['wechat_contact'] == '13800138002'
    assert len(messages) == 2
    client.patch(f'/api/admin/service-packages/{package["id"]}', headers=manager,
                 json={'name': '新名称', 'price_yuan': '123', 'enabled': False})
    rows = client.get('/api/admin/package-interests', headers=manager).json()
    assert rows['total'] == 1
    item = rows['items'][0]
    assert item['id'] == iid and item['package_name'] == package['name']
    assert item['price_fen'] == 9999 and item['mail_status'] == 'sent'
    assert item['username'] == 'alice'
    assert item['wechat_id'] == '' and item['wechat_mobile'] == '13800138002'
    assert item['feishu_mobile'] == '13800138001'
    account = next(user for user in client.get('/api/admin/users', headers=manager).json()
                   if user['username'] == 'alice')
    assert account['wechat_contact'] == '13800138002'
    assert client.get('/api/admin/package-interests', headers=alice).status_code == 403
    assert client.post(f'/api/admin/package-interests/{iid}/retry-email', headers=alice).status_code == 403


@pytest.mark.parametrize('contact', ['', '   ', 'bad\r\ncontact', '123', '+0123456789'])
def test_invalid_contacts_do_not_create_interest(client, contact):
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    assert submit(client, alice, package['id'], contact, contact_type='phone').status_code == 422
    assert client.get('/api/admin/package-interests', headers=manager).json()['total'] == 0


def test_interest_failure_is_saved_and_admin_can_retry(client, monkeypatch):
    from app.services import email_auth
    def failed(**kwargs):
        raise smtplib.SMTPAuthenticationError(535, b'secret-do-not-expose')
    monkeypatch.setattr(email_auth, 'send_notification', failed)
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    response = submit(client, alice, package['id'], '13800138000')
    assert response.status_code == 201
    iid = response.json()['id']
    rows = client.get('/api/admin/package-interests', headers=manager).json()
    assert rows['items'][0]['mail_status'] == 'failed'
    assert 'secret-do-not-expose' not in str(rows)
    delivered = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: delivered.append(kwargs))
    response = client.post(f'/api/admin/package-interests/{iid}/retry-email', headers=manager)
    assert response.status_code == 202 and len(delivered) == 1
    assert client.get('/api/admin/package-interests?mail_status=sent', headers=manager).json()['total'] == 1
    assert client.post(f'/api/admin/package-interests/{iid}/retry-email', headers=manager).status_code == 409


def test_parallel_submissions_send_one_notification(client, monkeypatch):
    from app.services import email_auth
    messages = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: messages.append(kwargs))
    manager, alice, bob = login(client, 'manager'), login(client, 'alice'), login(client, 'bob')
    package = create_package(client, manager)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: submit(client, alice, package['id']), range(2)))
    assert sorted(r.status_code for r in results) == [200, 201]
    assert len(messages) == 1
    assert client.get('/api/service-packages', headers=bob).json()[0]['interest'] is None
    assert client.get('/api/service-packages', headers=alice).json()[0]['interest']['contact'] == '13800138001'


def test_disabled_package_and_admin_privacy(client, monkeypatch):
    from app.services import email_auth
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: None)
    manager, alice = login(client, 'manager'), login(client, 'alice')
    disabled = create_package(client, manager, enabled=False)
    assert submit(client, alice, disabled['id']).status_code == 404
    package = create_package(client, manager)
    assert submit(client, manager, package['id']).status_code == 201
    assert client.get('/api/admin/package-interests', headers=manager).json()['total'] == 0
    root = client.post('/api/login', json={'username': 'root', 'password': 'root'}).json()
    headers = {'Authorization': 'Bearer ' + root['token']}
    assert client.get('/api/admin/package-interests', headers=headers).json()['total'] == 1


def test_pending_mail_recovers_and_active_lease_is_not_sent_twice(client, monkeypatch):
    from app.db import connect, initialize
    from app.services import email_auth, package_interests
    messages = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: messages.append(kwargs))
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    uid = client.get('/api/me', headers=alice).json()['id']
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        item, _, _ = package_interests.create(db, uid, package['id'], 'wechat', 'recover_me')
    initialize()
    with connect() as db:
        db.execute("UPDATE package_interests SET mail_status='processing',lease_until=? WHERE id=?", (10**12, item['id']))
    package_interests.process_notification(item['id'])
    assert not messages
    with connect() as db:
        db.execute('UPDATE package_interests SET lease_until=0 WHERE id=?', (item['id'],))
    package_interests.process_pending()
    assert len(messages) == 1
    package_interests.process_pending()
    assert len(messages) == 1
    listed = client.get('/api/admin/package-interests?page_size=1&q=recover_me', headers=manager)
    assert listed.json()['total'] == 1 and listed.json()['items'][0]['mail_status'] == 'sent'
    assert listed.headers['cache-control'] == 'no-store'


def test_hourly_limit_and_interest_backup(client, monkeypatch):
    import io
    import json
    import zipfile
    from app.config import load_config
    from app.db import connect
    from app.services import email_auth, package_interests, backups
    config = load_config()
    config['package_interests']['max_per_hour'] = 1
    monkeypatch.setattr(package_interests, 'load_config', lambda: config)
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: None)
    manager, alice = login(client, 'manager'), login(client, 'alice')
    first, second = (create_package(client, manager, name=name) for name in ('套餐甲', '套餐乙'))
    assert submit(client, alice, first['id']).status_code == 201
    assert submit(client, alice, first['id']).status_code == 200
    assert submit(client, alice, second['id']).status_code == 429
    output = io.BytesIO()
    with connect() as db:
        backups.write_backup(db, ['credits'], output)
    with zipfile.ZipFile(output) as archive:
        records = json.loads(archive.read('credits/package_interests.json'))['rows']
        assert len(records) == 1 and records[0]['mail_status'] == 'sent'


def test_notification_uses_real_smtp_transport_with_plaintext_body(email_client):
    from app.services import email_auth
    _, settings, messages, transport, _ = email_client
    email_auth.send_notification(recipient='3076679680@qq.com', subject='知序 · 新的套餐购买意向',
        body='用户 alice\n套餐：复试辅导\n微信号：wechat_id', message_id='<interest-test@scu.local>')
    assert len(messages) == 1
    assert str(messages[0]['To']) == '3076679680@qq.com'
    assert messages[0]['Message-ID'] == '<interest-test@scu.local>'
    assert '微信号：wechat_id' in messages[0].get_content()
    assert messages[0].get_content_type() == 'text/plain'
    assert transport[0][1:3] == (settings['smtp_host'], settings['smtp_port'])


def test_restore_blocks_background_email_delivery(client, monkeypatch):
    from app.db import connect
    from app.services import email_auth, package_interests, backup_maintenance
    messages = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: messages.append(kwargs))
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    uid = client.get('/api/me', headers=alice).json()['id']
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        package_interests.create(db, uid, package['id'], 'wechat', 'restore_test')
    with backup_maintenance.exclusive_restore():
        package_interests.process_pending()
    assert messages == []
    package_interests.process_pending()
    assert len(messages) == 1


def test_interest_paging_and_delete_respect_admin_visibility(client, monkeypatch):
    from app.db import connect
    from app.services import email_auth
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: None)
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    uid = client.get('/api/me', headers=alice).json()['id']
    with connect() as db:
        for index in range(12):
            pid = db.execute('''INSERT INTO service_packages(name,price_fen,created,updated)
                VALUES (?,1,1,1)''', (f'分页套餐{index}',)).lastrowid
            db.execute('''INSERT INTO package_interests(user_id,package_id,package_name,price_fen,
                contact_type,contact,created,notification_email,message_id)
                VALUES (?,?,?,1,'wechat','test',1,'test@example.com',?)''', (uid, pid, f'分页套餐{index}', str(index)))
    first = client.get('/api/admin/package-interests', headers=manager).json()
    second = client.get('/api/admin/package-interests?page=2', headers=manager).json()
    assert first['total'] == 12 and len(first['items']) == 10 and len(second['items']) == 2
    assert not {row['id'] for row in first['items']} & {row['id'] for row in second['items']}
    iid = second['items'][0]['id']
    assert client.delete(f'/api/admin/package-interests/{iid}', headers=alice).status_code == 403
    assert client.delete(f'/api/admin/package-interests/{iid}', headers=manager).status_code == 204
    assert client.delete(f'/api/admin/package-interests/{iid}', headers=manager).status_code == 404
    hidden = submit(client, manager, package['id']).json()['id']
    assert client.delete(f'/api/admin/package-interests/{hidden}', headers=manager).status_code == 404
    root_response = client.post('/api/login', json={'username': 'root', 'password': 'root'})
    root = {'Authorization': 'Bearer ' + root_response.json()['token']}
    assert client.delete(f'/api/admin/package-interests/{hidden}', headers=root).status_code == 204


def test_purchase_interest_stores_and_lists_wechat_id_and_phone_independently(client, monkeypatch):
    from app.services import email_auth
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: None)
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    response = client.post('/api/package-interests', headers=alice, json={
        'package_id': package['id'], 'contact_type': 'wechat', 'contact': 'alice_id',
        'wechat_id': 'alice_id', 'wechat_mobile': '13800138001', 'feishu_mobile': '13800138002',
    })
    assert response.status_code == 201, response.text
    row = client.get('/api/admin/package-interests', headers=manager).json()['items'][0]
    assert (row['wechat_id'], row['wechat_mobile']) == ('alice_id', '13800138001')

    updated = client.post('/api/package-interests', headers=alice, json={
        'package_id': package['id'], 'contact_type': 'wechat', 'contact': 'alice_id',
        'wechat_id': 'alice_id', 'wechat_mobile': '13800138003', 'feishu_mobile': '13800138002',
    })
    assert updated.status_code == 200
    row = client.get('/api/admin/package-interests', headers=manager).json()['items'][0]
    assert row['wechat_mobile'] == '13800138003'

    assert client.post('/api/package-interests', headers=alice, json={
        'package_id': package['id'], 'contact_type': 'wechat', 'contact': 'alice_id',
        'wechat_id': 'alice_id', 'wechat_mobile': 'not-a-phone', 'feishu_mobile': '13800138002',
    }).status_code == 422


def test_clearing_wechat_phone_keeps_it_blank_when_purchase_interest_is_reopened(client):
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    original = client.post('/api/package-interests', headers=alice, json={
        'package_id': package['id'], 'contact_type': 'wechat', 'contact': 'alice_id',
        'wechat_id': 'alice_id', 'wechat_mobile': '13800138001', 'feishu_mobile': '13800138002',
    })
    assert original.status_code == 201

    cleared = client.post('/api/package-interests', headers=alice, json={
        'package_id': package['id'], 'contact_type': 'wechat', 'contact': 'alice_id',
        'wechat_id': 'alice_id', 'wechat_mobile': '', 'feishu_mobile': '13800138002',
    })
    assert cleared.status_code == 200
    assert cleared.json()['wechat_id'] == 'alice_id'
    assert cleared.json()['wechat_mobile'] == ''

    reopened = client.get('/api/service-packages', headers=alice).json()[0]['interest']
    assert reopened['wechat_id'] == 'alice_id'
    assert reopened['wechat_mobile'] == ''


def test_delete_interest_blocks_active_delivery_and_cancels_pending_mail(client, monkeypatch):
    from app.db import connect
    from app.services import package_interests, email_auth
    messages = []
    monkeypatch.setattr(email_auth, 'send_notification', lambda **kwargs: messages.append(kwargs))
    manager, alice = login(client, 'manager'), login(client, 'alice')
    package = create_package(client, manager)
    uid = client.get('/api/me', headers=alice).json()['id']
    with connect() as db:
        item, _, _ = package_interests.create(db, uid, package['id'], 'wechat', 'delete_me')
        db.execute("UPDATE package_interests SET mail_status='processing',lease_until=? WHERE id=?", (10**12, item['id']))
    path = f'/api/admin/package-interests/{item["id"]}'
    assert client.delete(path, headers=manager).status_code == 409
    with connect() as db:
        db.execute("UPDATE package_interests SET mail_status='pending',lease_until=0 WHERE id=?", (item['id'],))
    assert client.delete(path, headers=manager).status_code == 204
    package_interests.process_notification(item['id'])
    assert not messages
    assert submit(client, alice, package['id']).status_code == 201
