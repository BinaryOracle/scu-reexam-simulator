"""Administrator module grants apply to already authenticated sessions."""
from test_admin_permissions import legacy_client, login


def test_grant_revoke_without_login(legacy_client):
    from app.db import connect, initialize
    headers = login(legacy_client, 'manager')
    uid = legacy_client.get('/api/me', headers=headers).json()['id']
    with connect() as db:
        db.execute('UPDATE users SET is_superadmin=0 WHERE id=?', (uid,))
        db.execute('DELETE FROM admin_permissions WHERE user_id=?', (uid,))
    assert legacy_client.get('/api/admin/home-layout', headers=headers).status_code == 403
    with connect() as db:
        db.execute('INSERT INTO admin_permissions VALUES (?,?)', (uid, 'home_layout'))
    assert legacy_client.get('/api/admin/home-layout', headers=headers).status_code == 200
    with connect() as db:
        db.execute('DELETE FROM admin_permissions WHERE user_id=?', (uid,))
    initialize()
    assert legacy_client.get('/api/admin/home-layout', headers=headers).status_code == 403


import pytest


@pytest.mark.parametrize('method,path', [
    ('get', '/api/admin/users'), ('get', '/api/admin/service-packages'),
    ('get', '/api/admin/training/settings'), ('get', '/api/admin/coding/stages'),
    ('get', '/api/admin/question-bank'), ('get', '/api/admin/interviews'),
    ('get', '/api/admin/contests'), ('get', '/api/admin/announcements'),
    ('get', '/api/admin/home-layout'), ('get', '/api/admin/credit-settings'),
    ('get', '/api/admin/model-settings'), ('get', '/api/admin/contest-participants'),
    ('get', '/api/courses?scope=managed'), ('get', '/api/live/people'),
    ('post', '/api/courses'), ('post', '/api/admin/contests'),
    ('post', '/api/admin/trends/generate'), ('post', '/api/coding/comments/1/pin'),
])
def test_zero_grant_management_requests_forbidden(legacy_client, method, path):
    from app.db import connect
    headers = login(legacy_client, 'manager')
    with connect() as db:
        db.execute('UPDATE users SET is_superadmin=0 WHERE username=?', ('manager',))
        db.execute('DELETE FROM admin_permissions')
    assert legacy_client.request(method, path, headers=headers, json={} if method != 'get' else None).status_code == 403


def test_root_catalog_and_new_administrator_defaults(legacy_client):
    from app.db import connect, initialize
    from app.services.admin_access import PERMISSION_IDS, effective_permissions
    with connect() as db:
        root = db.execute('SELECT * FROM users WHERE is_superadmin=1').fetchone()
        assert effective_permissions(db, root) == list(PERMISSION_IDS)
        db.execute("INSERT INTO users(username,password,is_admin) VALUES ('newadmin','unused',1)")
    initialize()
    with connect() as db:
        user = db.execute("SELECT * FROM users WHERE username='newadmin'").fetchone()
        assert effective_permissions(db, user) == []


def test_legacy_admin_grants_seed_only_during_migration(legacy_client):
    from app.db import connect, initialize
    from app.services.admin_access import PERMISSION_IDS
    with connect() as db:
        db.execute('DELETE FROM admin_permissions')
        db.execute('PRAGMA user_version=59')
    initialize()
    with connect() as db:
        uid = db.execute("SELECT id FROM users WHERE username='manager'").fetchone()[0]
        assert db.execute('SELECT COUNT(*) FROM admin_permissions WHERE user_id=?', (uid,)).fetchone()[0] == len(PERMISSION_IDS)
        db.execute('DELETE FROM admin_permissions WHERE user_id=?', (uid,))
    initialize()
    with connect() as db:
        assert db.execute('SELECT COUNT(*) FROM admin_permissions WHERE user_id=?', (uid,)).fetchone()[0] == 0


@pytest.mark.parametrize('permission,path,blocked', [
    ('users', '/api/admin/user-options', '/api/admin/service-packages'),
    ('packages', '/api/admin/course-options', '/api/courses?scope=managed'),
    ('contests', '/api/admin/contest-participants', '/api/admin/users'),
])
def test_module_picker_does_not_open_dependent_management(legacy_client, permission, path, blocked):
    from app.db import connect
    headers = login(legacy_client, 'manager')
    with connect() as db:
        uid = db.execute("SELECT id FROM users WHERE username='manager'").fetchone()[0]
        db.execute('UPDATE users SET is_superadmin=0 WHERE id=?', (uid,))
        db.execute('DELETE FROM admin_permissions')
        db.execute('INSERT INTO admin_permissions VALUES (?,?)', (uid, permission))
    assert legacy_client.get(path, headers=headers).status_code == 200
    assert legacy_client.get(blocked, headers=headers).status_code == 403


def test_contests_grant_reads_only_package_picker_fields(legacy_client):
    from app.db import connect
    headers = login(legacy_client, 'manager')
    created = legacy_client.post('/api/admin/service-packages', headers=headers,
        json={'name': '考试套餐', 'price_yuan': '10', 'description': 'private description'}).json()
    with connect() as db:
        uid = db.execute("SELECT id FROM users WHERE username='manager'").fetchone()[0]
        db.execute('UPDATE users SET is_superadmin=0 WHERE id=?', (uid,))
        db.execute('DELETE FROM admin_permissions')
        db.execute('INSERT INTO admin_permissions VALUES (?,?)', (uid, 'contests'))
    response = legacy_client.get('/api/admin/contest-package-options', headers=headers)
    assert response.status_code == 200
    assert response.json() == [{'id': created['id'], 'name': '考试套餐', 'enabled': True}]
    assert legacy_client.get('/api/admin/service-packages', headers=headers).status_code == 403


def test_packages_grant_uploads_and_previews_shared_markdown_images_only(legacy_client):
    from app.db import connect
    headers = login(legacy_client, 'manager')
    with connect() as db:
        uid = db.execute("SELECT id FROM users WHERE username='manager'").fetchone()[0]
        db.execute('UPDATE users SET is_superadmin=0 WHERE id=?', (uid,))
        db.execute('DELETE FROM admin_permissions')
        db.execute('INSERT INTO admin_permissions VALUES (?,?)', (uid, 'packages'))
    png = b'\x89PNG\r\n\x1a\n' + b'image content'
    response = legacy_client.post('/api/admin/announcements/assets', headers=headers,
        files={'file': ('package.png', png, 'image/png')})
    assert response.status_code == 201
    asset = response.json()
    image_url = '/api/admin/announcements/assets/' + asset['asset_id']
    assert legacy_client.get(image_url, headers=headers).content == png
    assert legacy_client.get('/api/admin/announcements', headers=headers).status_code == 403
    assert legacy_client.post('/api/admin/announcements', headers=headers, json={'title': 'forbidden'}).status_code == 403
    with connect() as db:
        db.execute('DELETE FROM admin_permissions WHERE user_id=?', (uid,))
    assert legacy_client.get(image_url, headers=headers).status_code == 403


def test_shared_image_reads_follow_ownership_and_package_references(legacy_client):
    from app.db import connect
    headers = login(legacy_client, 'manager')
    png = b'\x89PNG\r\n\x1a\nprivate image'
    asset = legacy_client.post('/api/admin/announcements/assets', headers=headers,
        files={'file': ('announcement.png', png, 'image/png')}).json()
    image_url = '/api/admin/announcements/assets/' + asset['asset_id']
    assert legacy_client.post('/api/admin/announcements', headers=headers,
        json={'title': '私有草稿', 'cover_url': asset['url']}).status_code == 201
    root_id = legacy_client.get('/api/me', headers=headers).json()['id']
    created = legacy_client.post('/api/admin/administrators', headers=headers,
        json={'username': 'image-manager', 'password': 'password123', 'admin_permissions': ['packages']}).json()
    package_headers = login(legacy_client, 'image-manager')
    assert legacy_client.get(image_url, headers=package_headers).status_code == 404
    own = legacy_client.post('/api/admin/announcements/assets', headers=package_headers,
        files={'file': ('own.png', png, 'image/png')}).json()
    assert legacy_client.get('/api/admin/announcements/assets/' + own['asset_id'], headers=package_headers).status_code == 200
    with connect() as db:
        db.execute('UPDATE users SET is_superadmin=0 WHERE id=?', (root_id,))
        db.execute('DELETE FROM admin_permissions WHERE user_id=?', (root_id,))
        db.execute('INSERT INTO admin_permissions VALUES (?,?)', (root_id, 'users'))
    assert legacy_client.get(image_url, headers=headers).status_code == 404
    with connect() as db:
        db.execute("INSERT INTO service_packages(name,description,price_fen,created,updated) VALUES (?,?,0,0,0)",
            ('套餐', '![](' + asset['url'] + ')'))
    assert legacy_client.get(image_url, headers=headers).status_code == 200
    assert legacy_client.get(image_url, headers=package_headers).status_code == 200
    assert legacy_client.post('/api/admin/announcements/assets', headers=headers,
        files={'file': ('forbidden.png', png, 'image/png')}).status_code == 403


@pytest.mark.parametrize('prefix', ['/api/announcements/assets/', '/api/admin/announcements/assets/'])
def test_package_save_cannot_launder_private_announcement_images(legacy_client, prefix):
    headers = login(legacy_client, 'manager')
    png = b'\x89PNG\r\n\x1a\nprivate announcement'
    asset = legacy_client.post('/api/admin/announcements/assets', headers=headers,
        files={'file': ('private.png', png, 'image/png')}).json()
    legacy_client.post('/api/admin/administrators', headers=headers,
        json={'username': 'package-editor', 'password': 'password123', 'admin_permissions': ['packages']})
    editor = login(legacy_client, 'package-editor')
    created = legacy_client.post('/api/admin/service-packages', headers=editor,
        json={'name': '可编辑套餐', 'price_yuan': '10'}).json()
    image_url = '/api/admin/announcements/assets/' + asset['asset_id']
    description = '![](' + prefix + asset['asset_id'] + ')'
    assert legacy_client.get(image_url, headers=editor).status_code == 404
    assert legacy_client.post('/api/admin/service-packages', headers=editor,
        json={'name': '越权引用', 'price_yuan': '10', 'description': description}).status_code == 403
    assert legacy_client.patch('/api/admin/service-packages/' + str(created['id']), headers=editor,
        json={'description': description}).status_code == 403
    assert legacy_client.get(image_url, headers=editor).status_code == 404
    own = legacy_client.post('/api/admin/announcements/assets', headers=editor,
        files={'file': ('own.png', png, 'image/png')}).json()
    assert legacy_client.patch('/api/admin/service-packages/' + str(created['id']), headers=editor,
        json={'description': '![](' + prefix + own['asset_id'] + ')'}).status_code == 200
