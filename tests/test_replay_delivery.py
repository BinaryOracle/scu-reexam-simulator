from test_system import client, login
from test_live import active_lesson


def test_smooth_replay_uses_same_permissions_ranges_and_deletion(client, monkeypatch):
    from app.db import connect
    from app.routes.live import private_path
    from app.services import replay_optimizer as replay
    admin, alice, cid, lid, _ = active_lesson(client, monkeypatch)
    with connect() as db:
        rid = db.execute("INSERT INTO live_recordings(lesson_id,status,path) VALUES (?,'ready','delivery.mp4')", (lid,)).lastrowid
    original = private_path('recordings', 'delivery.mp4')
    original.write_bytes(b'original recording')
    smooth = replay.destination(original, replay.options())
    smooth.parent.mkdir(parents=True)
    smooth.write_bytes(b'smooth playback')
    ticket = client.post(f'/api/live/recordings/{rid}/playback', headers=alice).json()
    assert '&quality=smooth&v=' in ticket['url']
    assert [source['quality'] for source in ticket['sources']] == ['smooth', 'original']
    response = client.get(ticket['url'], headers={'Range': 'bytes=2-5'})
    assert response.status_code == 206
    assert response.content == b'ooth'
    assert response.headers['cache-control'].startswith('private, max-age=')
    assert 'must-revalidate' not in response.headers['cache-control']
    assert int(response.headers['cache-control'].split('max-age=')[1].split(',')[0]) > 60
    assert response.headers.get('etag')
    assert response.headers.get('last-modified')
    assert response.headers['accept-ranges'] == 'bytes'
    assert response.headers['x-accel-buffering'] == 'no'
    fast_original = replay.destination(original, replay.options(), 'original')
    fast_original.write_bytes(b'fast original playback')
    ticket = client.post(f'/api/live/recordings/{rid}/playback', headers=alice).json()
    original_url = ticket['sources'][1]['url']
    assert client.get(original_url, headers={'Range': 'bytes=0-3'}).content == b'fast'
    assert client.get(f'/api/live/recordings/{rid}/file?quality=smooth').status_code == 401
    uid = client.get('/api/me', headers=alice).json()['id']
    with connect() as db:
        db.execute('UPDATE users SET is_active=0 WHERE id=?', (uid,))
    assert client.get(ticket['url']).status_code == 401
    assert client.delete(f'/api/live/recordings/{rid}', headers=admin).status_code == 200
    assert not smooth.exists()
    assert not fast_original.exists()
    assert not original.exists()


def test_unprepared_replay_keeps_original_and_never_silently_serves_wrong_quality(client, monkeypatch):
    from app.db import connect
    from app.routes.live import private_path
    _, alice, _, lid, _ = active_lesson(client, monkeypatch)
    with connect() as db:
        rid = db.execute("INSERT INTO live_recordings(lesson_id,status,path) VALUES (?,'ready','unprepared.mp4')", (lid,)).lastrowid
    private_path('recordings', 'unprepared.mp4').write_bytes(b'original')
    ticket = client.post(f'/api/live/recordings/{rid}/playback', headers=alice).json()
    assert len(ticket['sources']) == 1
    assert client.get(ticket['url']).content == b'original'
    from app.services import replay_optimizer as replay
    path = private_path('recordings', 'unprepared.mp4')
    prepared = replay.destination(path, replay.options(), 'original')
    prepared.parent.mkdir(parents=True)
    prepared.write_bytes(b'prepared original')
    assert client.get(ticket['url']).content == b'original'
    assert client.get(f'/api/live/recordings/{rid}/file?quality=smooth', headers=alice).status_code == 409
