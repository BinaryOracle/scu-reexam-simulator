"""Administrator identities and grants are exclusively managed by the superadministrator."""
import pytest
from test_system import client, login


def owner(client):
    result = client.post('/api/login', json={'username': 'root', 'password': 'root'})
    assert result.status_code == 200
    return {'Authorization': 'Bearer ' + result.json()['token']}


def create(client, headers, **overrides):
    return client.post('/api/admin/administrators', headers=headers, json={
        'username': 'lesson-editor', 'password': 'editor-password',
        'admin_permissions': ['courses', 'announcements'], **overrides,
    })


def test_root_manages_administrators_separately_from_students(client):
    root = owner(client)
    created = create(client, root)
    assert created.status_code == 201, created.text
    account = created.json()
    assert account['is_admin'] is True and account['is_superadmin'] is False
    assert set(account['admin_permissions']) == {'courses', 'announcements'}
    assert 'password' not in account and 'password_ciphertext' not in account
    listing = client.get('/api/admin/administrators', headers=root).json()
    assert {row['username'] for row in listing} == {'root', 'manager', 'lesson-editor'}
    assert all(row['is_admin'] for row in listing)
    students = client.get('/api/admin/users', headers=root).json()
    assert {row['username'] for row in students} == {'alice', 'bob'}
    assert not any(row['is_admin'] for row in students)
    catalog = client.get('/api/admin/administrators/modules', headers=root).json()
    assert len(catalog) == 13
    assert {'courses', 'users', 'system_settings'} <= {module['id'] for module in catalog}


def test_new_admin_defaults_to_no_grants_and_changes_take_effect_in_the_existing_session(client):
    root = owner(client)
    created = create(client, root, admin_permissions=[])
    assert created.status_code == 201, created.text
    uid = created.json()['id']
    editor = client.post('/api/login', json={'username': 'lesson-editor', 'password': 'editor-password'})
    headers = {'Authorization': 'Bearer ' + editor.json()['token']}
    assert client.get('/api/me', headers=headers).json()['admin_permissions'] == []
    assert client.get('/api/admin/home-layout', headers=headers).status_code == 403
    updated = client.patch(f'/api/admin/administrators/{uid}', headers=root,
                           json={'admin_permissions': ['home_layout']})
    assert updated.status_code == 200, updated.text
    assert client.get('/api/admin/home-layout', headers=headers).status_code == 200
    assert client.patch(f'/api/admin/administrators/{uid}', headers=root,
                        json={'admin_permissions': []}).status_code == 200
    assert client.get('/api/admin/home-layout', headers=headers).status_code == 403


@pytest.mark.parametrize('permission', [['does-not-exist'], ['users', 'users']])
def test_unknown_or_duplicate_permissions_are_rejected_without_creating_an_account(client, permission):
    root = owner(client)
    result = create(client, root, admin_permissions=permission)
    assert result.status_code == 422, result.text
    assert 'lesson-editor' not in {row['username'] for row in client.get('/api/admin/administrators', headers=root).json()}


def test_administrator_management_is_root_only_and_ordinary_apis_cannot_bypass_it(client):
    root = owner(client)
    manager, alice = login(client, 'manager'), login(client, 'alice')
    uid = client.get('/api/me', headers=manager).json()['id']
    for actor in (manager, alice):
        assert client.get('/api/admin/administrators', headers=actor).status_code == 403
        assert client.get('/api/admin/administrators/modules', headers=actor).status_code == 403
        assert create(client, actor).status_code == 403
        assert client.patch(f'/api/admin/administrators/{uid}', headers=actor, json={'admin_permissions': ['users']}).status_code == 403
        assert client.post(f'/api/admin/administrators/{uid}/password', headers=actor, json={'password': 'new'}).status_code == 403
        assert client.post(f'/api/admin/administrators/{uid}/reveal-password', headers=actor).status_code == 403
        assert client.delete(f'/api/admin/administrators/{uid}', headers=actor).status_code == 403
    for actor in (root, manager):
        assert client.post('/api/admin/users', headers=actor, json={'username': 'escape', 'password': '1', 'is_admin': True}).status_code == 403
        assert client.patch(f'/api/admin/users/{uid}', headers=actor, json={'is_active': False}).status_code == 404
        assert client.post(f'/api/admin/users/{uid}/password', headers=actor, json={'password': 'escape'}).status_code == 404
        assert client.post(f'/api/admin/users/{uid}/reveal-password', headers=actor).status_code == 404
        assert client.delete(f'/api/admin/users/{uid}', headers=actor).status_code == 404


def test_root_identity_cannot_be_disabled_or_deleted_but_its_credentials_can_change(client):
    root = owner(client)
    uid = client.get('/api/me', headers=root).json()['id']
    path = f'/api/admin/administrators/{uid}'
    assert client.delete(path, headers=root).status_code == 409
    for payload in ({'is_active': False}, {'admin_permissions': []}):
        assert client.patch(path, headers=root, json=payload).status_code == 409
    result = client.patch(path, headers=root, json={'username': 'platform-owner'})
    assert result.status_code == 200, result.text
    assert result.json()['is_superadmin'] is True
    assert client.post(path+'/password', headers=root, json={'password': 'owner-new'}).status_code == 200
    assert client.get('/api/me', headers=root).status_code == 401
    logged = client.post('/api/login', json={'username': 'platform-owner', 'password': 'owner-new'})
    assert logged.status_code == 200 and logged.json()['is_superadmin'] is True


def test_password_reveal_reset_disable_and_delete_preserve_isolation(client):
    from app.db import connect
    root = owner(client)
    created = create(client, root)
    assert created.status_code == 201, created.text
    uid = created.json()['id']; path = f'/api/admin/administrators/{uid}'
    revealed = client.post(path+'/reveal-password', headers=root)
    assert revealed.json()['password'] == 'editor-password'
    assert 'no-store' in revealed.headers['cache-control']
    logged = client.post('/api/login', json={'username': 'lesson-editor', 'password': 'editor-password'})
    headers = {'Authorization': 'Bearer ' + logged.json()['token']}
    assert client.post(path+'/password', headers=root, json={'password': 'editor-new'}).status_code == 200
    assert client.get('/api/me', headers=headers).status_code == 401
    logged = client.post('/api/login', json={'username': 'lesson-editor', 'password': 'editor-new'})
    headers = {'Authorization': 'Bearer ' + logged.json()['token']}
    assert client.patch(path, headers=root, json={'is_active': False}).status_code == 200
    assert client.get('/api/me', headers=headers).status_code == 401
    assert client.delete(path, headers=root).status_code == 204
    with connect() as db:
        assert not db.execute('SELECT 1 FROM admin_permissions WHERE user_id=?', (uid,)).fetchone()
        assert not db.execute('PRAGMA foreign_key_check').fetchall()


def test_admin_editor_rejects_student_ids_and_duplicate_identity_atomically(client):
    root = owner(client)
    student = client.get('/api/admin/users', headers=root).json()[0]
    path = f"/api/admin/administrators/{student['id']}"
    assert client.patch(path, headers=root, json={'username': 'changed'}).status_code == 404
    assert client.delete(path, headers=root).status_code == 404
    response = create(client, root, username='alice')
    assert response.status_code == 409
    response = create(client, root, is_superadmin=True)
    assert response.status_code == 422
