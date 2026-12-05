"""Package snapshots, reversible catalog visibility, and inviter-only purchase details."""
import json

import pytest
from test_system import client, login


def setup_accounts(client):
    from app.db import connect
    manager, alice, bob = (login(client, name) for name in ('manager', 'alice', 'bob'))
    aid = client.get('/api/me', headers=alice).json()['id']
    bid = client.get('/api/me', headers=bob).json()['id']
    with connect() as db:
        db.execute('UPDATE users SET referrer_id=? WHERE id=?', (aid, bid))
    return manager, alice, bob, bid


def create_package(client, manager, **changes):
    payload = {'name': '复试辅导', 'description': '## 课程说明\n\n**重点训练**', 'price_yuan': '99.99', **changes}
    response = client.post('/api/admin/service-packages', headers=manager, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_package_catalog_requires_admin_and_validates_money(client):
    manager, alice, _, _ = setup_accounts(client)
    assert client.get('/api/admin/service-packages', headers=alice).status_code == 403
    package = create_package(client, manager)
    assert package['price_fen'] == 9999 and package['rebate_basis_points'] == 500
    assert '<strong>重点训练</strong>' in package['description_html']
    for changes in ({'price_yuan': '-1'}, {'price_yuan': '1.001'}, {'rebate_percent': '101'},
                    {'name': '   '}, {'enabled': 'yes'}, {'price_yuan': True}):
        response = client.post('/api/admin/service-packages', headers=manager, json={
            'name': 'invalid', 'price_yuan': '10', **changes})
        assert response.status_code == 422, response.text
    escaped = create_package(client, manager, name='安全描述', description='<script>alert(1)</script>')
    assert '<script>' not in escaped['description_html']


def test_purchase_snapshot_totals_and_referrer_privacy(client):
    manager, alice, bob, bid = setup_accounts(client)
    package = create_package(client, manager)
    path = f'/api/admin/users/{bid}/package-purchases'
    assert client.post(path, headers=alice, json={'package_id': package['id']}).status_code == 403
    bought = client.post(path, headers=manager, json={'package_id': package['id']})
    assert bought.status_code == 201, bought.text
    assert client.post(path, headers=manager, json={'package_id': package['id']}).status_code == 409
    response = client.patch(f'/api/admin/service-packages/{package["id"]}', headers=manager,
                           json={'price_yuan': '1000', 'rebate_percent': '20'})
    assert response.status_code == 200
    details = client.get(path, headers=manager).json()
    assert details['purchase_total_fen'] == 9999 and details['rebate_total_fen'] == 500
    assert details['rebate_status'] == 'pending'
    assert details['items'][0]['rebate_basis_points'] == 500
    invited = client.get('/api/profile/referrals', headers=alice).json()['items'][0]
    assert invited['id'] == bid
    assert invited['purchase_total_fen'] == details['purchase_total_fen']
    assert client.get(f'/api/profile/referrals/{bid}/package-purchases', headers=alice).json() == details
    assert client.get(f'/api/profile/referrals/{bid}/package-purchases', headers=bob).status_code == 404
    listed = next(row for row in client.get('/api/admin/users', headers=manager).json() if row['id'] == bid)
    assert listed['rebate_total_fen'] == 500 and listed['rebate_status'] == 'pending'
    assert listed['package_purchases'] == [{'package_id': package['id'], 'package_name': '复试辅导', 'price_fen': 9999}]


def test_catalog_disable_hides_then_restores_purchases_and_settlement(client):
    manager, alice, _, bid = setup_accounts(client)
    package = create_package(client, manager)
    path = f'/api/admin/users/{bid}/package-purchases'
    client.post(path, headers=manager, json={'package_id': package['id']})
    assert client.patch(f'/api/admin/users/{bid}/rebate', headers=manager, json={'redeemed': True}).json()['rebate_status'] == 'redeemed'
    update = f'/api/admin/service-packages/{package["id"]}'
    assert client.patch(update, headers=manager, json={'enabled': False}).status_code == 200
    hidden = client.get(path, headers=manager).json()
    assert hidden['items'] == [] and hidden['rebate_total_fen'] == 0 and hidden['rebate_status'] == 'unset'
    assert client.post(path, headers=manager, json={'package_id': package['id']}).status_code == 409
    assert client.patch(f'/api/admin/users/{bid}/rebate', headers=manager, json={'redeemed': True}).status_code == 409
    client.patch(update, headers=manager, json={'enabled': True})
    restored = client.get(path, headers=manager).json()
    assert restored['rebate_status'] == 'redeemed' and restored['rebate_total_fen'] == 500
    second = create_package(client, manager, name='项目辅导', price_yuan='10')
    client.post(path, headers=manager, json={'package_id': second['id']})
    mixed = client.get(path, headers=manager).json()
    assert mixed['rebate_status'] == 'pending'
    assert mixed['pending_rebate_fen'] == 50 and mixed['redeemed_rebate_fen'] == 500
    pid = restored['items'][0]['id']
    assert client.delete(f'{path}/{pid}', headers=manager).status_code == 204
    assert client.get(path, headers=manager).json()['purchase_total_fen'] == 1000
    client.patch(update, headers=manager, json={'enabled': False})
    client.patch(update, headers=manager, json={'enabled': True})
    assert len(client.get(path, headers=manager).json()['items']) == 1


def test_no_inviter_has_unset_rebate_and_legacy_notes_are_not_exposed(client):
    manager = login(client, 'manager')
    from app.db import connect
    with connect() as db:
        uid = db.execute("SELECT id FROM users WHERE username='bob'").fetchone()[0]
        db.execute("UPDATE users SET purchase_service='不明金额的旧记录',rebate_redeemed=1 WHERE id=?", (uid,))
    user = next(row for row in client.get('/api/admin/users', headers=manager).json() if row['id'] == uid)
    assert 'legacy_purchase_note' not in user
    package = create_package(client, manager, price_yuan='388', rebate_percent='5')
    path = f'/api/admin/users/{uid}/package-purchases'
    assert client.get(path, headers=manager).json()['purchase_total_fen'] == 0
    client.post(path, headers=manager, json={'package_id': package['id']})
    data = client.get(path, headers=manager).json()
    assert data['purchase_total_fen'] == 38800 and data['rebate_total_fen'] == 1940 and data['rebate_status'] == 'unset'
    assert data['items'][0]['rebate_fen'] == 1940
    assert client.patch(f'/api/admin/users/{uid}/rebate', headers=manager, json={'redeemed': True}).status_code == 409
    admin_id = client.get('/api/me', headers=manager).json()['id']
    assert client.get(f'/api/admin/users/{admin_id}/package-purchases', headers=manager).status_code == 404


def test_package_purchases_survive_account_credit_backup_restore(client):
    from test_backups import export, restore, root
    manager, _, _, bid = setup_accounts(client)
    package = create_package(client, manager)
    path = f'/api/admin/users/{bid}/package-purchases'
    client.post(path, headers=manager, json={'package_id': package['id']})
    client.patch(f'/api/admin/users/{bid}/rebate', headers=manager, json={'redeemed': True})
    owner = root(client)
    archive = export(client, owner, ['credits'])
    client.patch(f'/api/admin/service-packages/{package["id"]}', headers=manager, json={'enabled': False})
    result = restore(client, owner, archive)
    assert result.status_code == 200, result.text
    data = client.get(path, headers=login(client, 'manager')).json()
    assert data['purchase_total_fen'] == 9999 and data['rebate_total_fen'] == 500
    assert data['rebate_status'] == 'redeemed'


@pytest.mark.parametrize('enabled', [True, False])
def test_delete_package_without_associations_regardless_of_shelf_status(client, enabled):
    manager, alice, _, _ = setup_accounts(client)
    package = create_package(client, manager, enabled=enabled)
    other = create_package(client, manager)
    path = f'/api/admin/service-packages/{package["id"]}'
    assert client.delete(path, headers=alice).status_code == 403
    assert client.delete(path, headers=manager).status_code == 204
    assert client.delete(path, headers=manager).status_code == 404
    assert [p['id'] for p in client.get('/api/admin/service-packages', headers=manager).json()] == [other['id']]


@pytest.mark.parametrize('mail_status', ['pending', 'processing', 'sent', 'failed'])
def test_delete_package_blocks_purchase_interest_until_interest_deleted(client, mail_status):
    from app.db import connect
    from app.services import package_interests
    manager, alice, _, _ = setup_accounts(client)
    package = create_package(client, manager)
    uid = client.get('/api/me', headers=alice).json()['id']
    with connect() as db:
        item, _, _ = package_interests.create(db, uid, package['id'], 'wechat', 'test')
        db.execute('UPDATE package_interests SET mail_status=? WHERE id=?', (mail_status, item['id']))
    path = f'/api/admin/service-packages/{package["id"]}'
    client.patch(path, headers=manager, json={'enabled': False})
    response = client.delete(path, headers=manager)
    assert response.status_code == 409 and '购买意向' in response.json()['detail']
    with connect() as db:
        assert db.execute('SELECT mail_status FROM package_interests WHERE id=?', (item['id'],)).fetchone()[0] == mail_status
        assert db.execute('SELECT 1 FROM service_packages WHERE id=?', (package['id'],)).fetchone()
    assert client.delete(f'/api/admin/package-interests/{item["id"]}', headers=manager).status_code == 204
    assert client.delete(path, headers=manager).status_code == 204


def test_delete_package_retains_active_and_removed_user_mount_history(client):
    manager, _, _, bid = setup_accounts(client)
    package = create_package(client, manager)
    path = f'/api/admin/service-packages/{package["id"]}'
    purchase_path = f'/api/admin/users/{bid}/package-purchases'
    purchase = client.post(purchase_path, headers=manager, json={'package_id': package['id']}).json()
    for removed in (False, True):
        if removed:
            assert client.delete(f'{purchase_path}/{purchase["items"][0]["id"]}', headers=manager).status_code == 204
            client.patch(path, headers=manager, json={'enabled': False})
        response = client.delete(path, headers=manager)
        assert response.status_code == 409 and '用户挂载' in response.json()['detail']
    from app.db import connect
    with connect() as db:
        assert db.execute('SELECT COUNT(*) FROM service_package_purchases WHERE package_id=?', (package['id'],)).fetchone()[0] == 1
        assert not db.execute('PRAGMA foreign_key_check').fetchall()


def insert_rebate_snapshot(db, uid, bid, details, mail_status='sent'):
    # A retained request can outlive the purchases represented by its snapshot.
    return db.execute("""INSERT INTO rebate_requests(user_id,referred_user_id,username,referred_username,
        snapshot_key,details,amount_fen,contact_type,contact,created,queued_at,notification_email,message_id,mail_status)
        VALUES (?,?,'alice','bob','snapshot',?,500,'wechat','test',1,1,'admin@example.com','test-message',?)""",
        (uid, bid, json.dumps(details), mail_status)).lastrowid


@pytest.mark.parametrize('mail_status', ['pending', 'processing', 'sent', 'failed'])
def test_delete_package_blocks_retained_multi_package_rebate_snapshot(client, mail_status):
    from app.db import connect
    manager, alice, _, bid = setup_accounts(client)
    package, other = create_package(client, manager), create_package(client, manager)
    uid = client.get('/api/me', headers=alice).json()['id']
    details = [{'package_id': other['id'], 'package_name': other['name']},
               {'package_id': package['id'], 'package_name': package['name']}]
    with connect() as db:
        request_id = insert_rebate_snapshot(db, uid, bid, details, mail_status)
    for item in (package, other):
        path = f'/api/admin/service-packages/{item["id"]}'
        response = client.delete(path, headers=manager)
        assert response.status_code == 409 and '返利申请' in response.json()['detail']
    with connect() as db:
        assert json.loads(db.execute('SELECT details FROM rebate_requests WHERE id=?', (request_id,)).fetchone()[0]) == details
    assert client.delete(f'/api/admin/rebate-requests/{request_id}', headers=manager).status_code == 204
    assert client.delete(f'/api/admin/service-packages/{package["id"]}', headers=manager).status_code == 204


def test_delete_package_ignores_unrelated_rebate_ids_and_matching_names(client):
    from app.db import connect
    manager, alice, _, bid = setup_accounts(client)
    package = create_package(client, manager)
    uid = client.get('/api/me', headers=alice).json()['id']
    with connect() as db:
        request_id = insert_rebate_snapshot(db, uid, bid, [
            {'package_id': package['id'] + 10, 'package_name': package['name']}])
    assert client.delete(f'/api/admin/service-packages/{package["id"]}', headers=manager).status_code == 204
    with connect() as db:
        assert db.execute('SELECT 1 FROM rebate_requests WHERE id=?', (request_id,)).fetchone()
        assert not db.execute('PRAGMA foreign_key_check').fetchall()


def test_user_export_is_styled_xlsx_with_package_price_snapshot_and_filter(client):
    from io import BytesIO
    from zipfile import ZipFile
    from xml.etree import ElementTree

    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager, name='算法入门套餐', price_yuan='99.99')
    client.post(f'/api/admin/users/{uid}/package-purchases', headers=manager,
                json={'package_id': package['id']})
    client.patch(f'/api/admin/service-packages/{package["id"]}', headers=manager,
                 json={'price_yuan': '150'})
    assert client.post('/api/admin/users/export', headers=login(client, 'alice'),
                       json={'user_ids': [uid]}).status_code == 403
    response = client.post('/api/admin/users/export', headers=manager, json={'user_ids': [uid]})
    assert response.status_code == 200
    assert response.headers['content-type'].startswith(
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    assert response.content.startswith(b'PK')

    ns = {'x': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with ZipFile(BytesIO(response.content)) as archive:
        sheet = ElementTree.fromstring(archive.read('xl/worksheets/sheet1.xml'))
        strings = ElementTree.fromstring(archive.read('xl/sharedStrings.xml'))
        styles = ElementTree.fromstring(archive.read('xl/styles.xml'))
    shared = [''.join(item.itertext()) for item in strings.findall('x:si', ns)]
    autofilter = sheet.find('x:autoFilter', ns)
    assert autofilter is not None and autofilter.attrib['ref'].endswith('2')
    widths = sheet.findall('x:cols/x:col', ns)
    assert int(widths[0].attrib['min']) == 1 and int(widths[-1].attrib['max']) >= 16
    assert all(float(col.attrib['width']) >= 16 for col in widths)
    headers = sheet.findall('x:sheetData/x:row[@r="1"]/x:c', ns)
    labels = [shared[int(cell.find('x:v', ns).text)] for cell in headers]
    assert '算法入门套餐' in labels and not any(label.startswith('套餐：') for label in labels)
    assert '累计返利（元）' not in labels
    package_column = labels.index('算法入门套餐')
    row_two = sheet.findall('x:sheetData/x:row[@r="2"]/x:c', ns)
    assert float(row_two[package_column].find('x:v', ns).text) == 99.99
    assert any(alignment.attrib.get('horizontal') == 'center'
               for alignment in styles.findall('.//x:alignment', ns))
    assert client.post('/api/admin/users/export', headers=manager,
                       json={'user_ids': [uid, uid]}).status_code == 422
