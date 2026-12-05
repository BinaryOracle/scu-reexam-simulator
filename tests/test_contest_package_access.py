"""Contest package access is configured per contest, independently of course benefits."""
import json
import time

from test_service_packages import create_package, setup_accounts
from test_system import client


def test_contest_uses_selected_package_membership_and_manual_roster_independently(client):
    manager, _, bob, bob_id = setup_accounts(client)
    package = create_package(client, manager)
    now = time.time()
    response = client.post('/api/admin/contests', headers=manager, json={
        'title': '套餐专属模拟赛', 'starts': now - 10, 'ends': now + 3600,
        'package_ids': [package['id']],
        'problems': [{'title': '加法', 'statement': '计算 A+B', 'remote_problem_id': 'P1001'}],
    })
    assert response.status_code == 200, response.text
    cid = response.json()['id']
    path = f'/api/admin/users/{bob_id}/package-purchases'
    assert client.get(f'/api/contests/{cid}', headers=bob).status_code == 403
    purchase = client.post(path, headers=manager, json={'package_id': package['id']})
    assert purchase.status_code == 201, purchase.text
    assert client.get(f'/api/contests/{cid}', headers=bob).status_code == 200
    roster = client.get(f'/api/admin/contests/{cid}/participants', headers=manager).json()
    assert roster['participant_ids'] == []
    assert roster['package_ids'] == [package['id']]
    assert roster['package_participant_ids'] == [bob_id]
    assert any(item['id'] == package['id'] for item in roster['available_packages'])

    payload = {'title': '套餐专属模拟赛', 'starts': now - 10, 'ends': now + 3600,
               'participant_ids': [], 'package_ids': []}
    updated = client.put(f'/api/admin/contests/{cid}', headers=manager, json=payload)
    assert updated.status_code == 200, updated.text
    assert client.get(f'/api/contests/{cid}', headers=bob).status_code == 403

    payload.update(participant_ids=[bob_id], package_ids=[package['id']])
    assert client.put(f'/api/admin/contests/{cid}', headers=manager, json=payload).status_code == 200
    purchase_id = purchase.json()['items'][0]['id']
    assert client.delete(f'{path}/{purchase_id}', headers=manager).status_code == 204
    assert client.get(f'/api/contests/{cid}', headers=bob).status_code == 200
    payload['participant_ids'] = []
    assert client.put(f'/api/admin/contests/{cid}', headers=manager, json=payload).status_code == 200
    assert client.get(f'/api/contests/{cid}', headers=bob).status_code == 403


def test_legacy_package_contest_grants_migrate_to_contest_package_links(client):
    from app.db import connect, initialize

    manager, _, _, uid = setup_accounts(client)
    package = create_package(client, manager)
    contest = client.post('/api/admin/contests', headers=manager, json={
        'title': '迁移测试赛', 'starts': time.time() - 10, 'ends': time.time() + 3600,
        'problems': [{'title': '加法', 'statement': '计算 A+B', 'remote_problem_id': 'P1001'}],
    }).json()
    purchase = client.post(f'/api/admin/users/{uid}/package-purchases', headers=manager,
                                json={'package_id': package['id']}).json()['items'][0]
    with connect() as db:
        db.execute('''CREATE TABLE package_contest_grants(
            purchase_id INTEGER NOT NULL, contest_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            PRIMARY KEY(purchase_id,contest_id))''')
        db.execute('INSERT INTO package_contest_grants VALUES (?,?,?)', (purchase['id'], contest['id'], uid))
        benefits = json.loads(db.execute('SELECT benefits FROM service_packages WHERE id=?',
                                         (package['id'],)).fetchone()[0])
        benefits['contest_ids'] = [contest['id']]
        db.execute('UPDATE service_packages SET benefits=? WHERE id=?',
                   (json.dumps(benefits), package['id']))
    initialize()
    initialize()
    with connect() as db:
        assert db.execute('SELECT package_id FROM contest_service_packages WHERE contest_id=?',
                          (contest['id'],)).fetchone()[0] == package['id']
        benefits = json.loads(db.execute('SELECT benefits FROM service_packages WHERE id=?',
                                         (package['id'],)).fetchone()[0])
        assert 'contest_ids' not in benefits
        assert db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='package_contest_grants'").fetchone() is None


def test_package_benefits_reject_contest_ids(client):
    manager, *_ = setup_accounts(client)
    response = client.post('/api/admin/service-packages', headers=manager, json={
        'name': '比赛不属于套餐权益', 'price_yuan': '10', 'benefits': {'contest_ids': [1]},
    })
    assert response.status_code == 422
