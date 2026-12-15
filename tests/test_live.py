from test_system import client, login
import pytest


def test_livekit_missing_participant_returns_reconnect_action(monkeypatch):
    import asyncio
    from fastapi import HTTPException
    from livekit import api
    from livekit import api
    from app.services import live_media as media

    config = media.settings()
    monkeypatch.setattr(media, 'settings', lambda: {
        **config, 'url': 'wss://live.example.test', 'api_url': 'http://live.example.test'})
    monkeypatch.setattr(media, 'credentials', lambda: ('test-key', 'test-secret'))

    class FakeRoomService:
        async def update_participant(self, request):
            raise api.TwirpError('not_found', 'participant does not exist', status=404)

    class FakeClient:
        room = FakeRoomService()

        def __init__(self, *args, **kwargs):
            pass

        async def aclose(self):
            pass

    monkeypatch.setattr(media.api, 'LiveKitAPI', FakeClient)
    with pytest.raises(HTTPException) as failure:
        asyncio.run(media.call('room', 'update_participant', api.UpdateParticipantRequest()))

    assert failure.value.status_code == 409
    assert failure.value.detail == '课堂音视频连接已中断，正在恢复；请等待“连接正常”后重新点击共享屏幕。'


def test_livekit_missing_room_returns_actionable_error(monkeypatch):
    import asyncio
    from fastapi import HTTPException
    from livekit import api
    from app.services import live_media as media

    config = media.settings()
    monkeypatch.setattr(media, 'settings', lambda: {
        **config, 'url': 'wss://live.example.test', 'api_url': 'http://live.example.test'})
    monkeypatch.setattr(media, 'credentials', lambda: ('test-key', 'test-secret'))

    class FakeRoomService:
        async def delete_room(self, request):
            raise api.TwirpError('not_found', 'requested room does not exist', status=404)

    class FakeClient:
        room = FakeRoomService()

        def __init__(self, *args, **kwargs):
            pass

        async def aclose(self):
            pass

    monkeypatch.setattr(media.api, 'LiveKitAPI', FakeClient)
    with pytest.raises(HTTPException) as failure:
        asyncio.run(media.call('room', 'delete_room', api.DeleteRoomRequest(room='classroom-1')))

    assert failure.value.status_code == 404
    assert '找不到该直播房间' in failure.value.detail
    assert 'api_url' in failure.value.detail and 'url' in failure.value.detail


def create_course(client):
    admin = login(client, 'manager')
    alice = login(client, 'alice')
    uid = client.get('/api/me', headers=alice).json()['id']
    response = client.post('/api/live/courses', headers=admin, json={
        'title': '直播课程', 'host_id': uid, 'member_ids': [uid]})
    assert response.status_code == 200, response.text
    return admin, alice, response.json()['id']


def test_membership_host_and_unconfigured_media(client):
    admin, alice, cid = create_course(client)
    bob = login(client, 'bob')
    assert client.get(f'/api/live/courses/{cid}', headers=bob).status_code == 404
    lesson = client.post(f'/api/live/courses/{cid}/lessons', headers=admin,
                         json={'title': '第一课', 'starts_at': 1}).json()
    assert client.post(f"/api/live/lessons/{lesson['id']}/start", headers=admin).status_code == 403
    assert client.post(f"/api/live/lessons/{lesson['id']}/start", headers=alice).status_code == 503
    assert client.get('/api/live/courses', headers=alice).json()['items'][0]['id'] == cid


def test_private_material_and_forbidden_types(client):
    admin, alice, cid = create_course(client)
    lesson = client.post(f'/api/live/courses/{cid}/lessons', headers=admin,
                         json={'title': '资料课', 'starts_at': 1}).json()
    url = f"/api/live/lessons/{lesson['id']}/materials"
    assert client.post(url, headers=alice, files={'file': ('bad.html', b'<script>', 'text/html')}).status_code == 422
    response = client.post(url, headers=alice, files={'file': ('notes.txt', b'hello', 'text/plain')})
    assert response.status_code == 200, response.text
    file_url = f"/api/live/materials/{response.json()['id']}/file"
    assert client.get(file_url).status_code == 401
    assert client.get(file_url, headers=login(client, 'bob')).status_code == 404
    assert client.get(file_url, headers=alice).content == b'hello'


def configured(monkeypatch):
    from app.services import live_media as media
    original = media.settings
    monkeypatch.setattr(media, 'settings', lambda: {**original(), 'url': 'wss://live.example.test',
        'api_url': 'https://live.example.test', 'recording_enabled': True})
    monkeypatch.setenv('LIVEKIT_API_KEY', 'test-key')
    monkeypatch.setenv('LIVEKIT_API_SECRET', 'a' * 32)
    calls = []
    async def call(service, method, request):
        calls.append((service, method, request))
        from livekit import api
        if method == 'list_participants':
            return api.ListParticipantsResponse(participants=[api.ParticipantInfo(identity='1',
                tracks=[api.TrackInfo(type=api.TrackType.VIDEO, source=api.TrackSource.SCREEN_SHARE)])])
        return api.EgressInfo(egress_id='EG_test', status=api.EgressStatus.EGRESS_STARTING)
    monkeypatch.setattr(media, 'call', call)
    return calls


def active_lesson(client, monkeypatch):
    calls = configured(monkeypatch)
    admin, alice, cid = create_course(client)
    lid = client.post(f'/api/live/courses/{cid}/lessons', headers=admin,
                     json={'title': '互动课', 'starts_at': 1}).json()['id']
    assert client.post(f'/api/live/lessons/{lid}/start', headers=alice).status_code == 200
    assert client.post(f'/api/live/lessons/{lid}/join', headers=alice).status_code == 200
    return admin, alice, cid, lid, calls


def test_join_token_room_grants_presence_chat_and_end(client, monkeypatch):
    import jwt
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    token = client.post(f'/api/live/lessons/{lid}/join', headers=alice).json()['token']
    claims = jwt.decode(token, 'a' * 32, algorithms=['HS256'], options={'verify_aud': False})
    assert claims['video']['room'] == f'classroom-{lid}'
    assert claims['video']['canPublishSources'] == ['microphone', 'camera']
    assert claims['video']['canPublishData'] is False
    assert claims['exp'] - claims['nbf'] <= 120
    base = f'/api/live/lessons/{lid}'
    assert client.post(base + '/presence', headers=alice, json={'hand': True}).json()['members'][0]['hand'] is True
    message = client.post(base + '/messages', headers=alice, json={'content': 'hello'})
    assert message.status_code == 200
    assert client.get(base + '/state?after=' + str(message.json()['id']), headers=alice).json()['messages'] == []
    assert client.post(base + '/like', headers=alice).json()['likes'] == 1
    assert client.post(base + '/end', headers=alice).json()['status'] == 'ended'
    assert client.post(base + '/join', headers=alice).status_code == 409
    assert client.post(base + '/start', headers=alice).status_code == 409
    assert calls[-1][1] == 'delete_room'


def test_compact_heartbeat_keeps_moderated_state_and_returns_no_history(client, monkeypatch):
    _, alice, _, lid, _ = active_lesson(client, monkeypatch)
    url = f'/api/live/lessons/{lid}'
    client.post(url + '/messages', headers=alice, json={'content': '课堂讨论'}).raise_for_status()
    for changes in ({'hand': True}, {'request_share': True}, {}, {'hand': False}):
        response = client.post(url + '/presence?compact=true', headers=alice, json=changes)
        assert response.status_code == 204 and response.content == b''
    snapshot = client.get(url + '/state', headers=alice).json()
    assert snapshot['members'][0]['request_share'] and not snapshot['members'][0]['hand']
    assert [m['content'] for m in snapshot['messages']] == ['课堂讨论']
    client.post(url + '/leave', headers=alice).raise_for_status()
    assert client.post(url + '/presence?compact=true', headers=alice, json={}).status_code == 409


def test_join_restores_a_live_room_after_media_idle_cleanup(client, monkeypatch):
    from app.services import live_media as media

    _, alice, _, lid, calls = active_lesson(client, monkeypatch)
    original_token = media.token
    calls.clear()

    def token_after_room_creation(*args):
        assert calls and calls[-1][1] == 'create_room'
        assert calls[-1][2].name == f'classroom-{lid}'
        assert calls[-1][2].max_participants == media.settings()['max_participants']
        return original_token(*args)

    monkeypatch.setattr(media, 'token', token_after_room_creation)
    response = client.post(f'/api/live/lessons/{lid}/join', headers=alice)
    assert response.status_code == 200, response.text


def test_room_restoration_failure_does_not_admit_a_learner(client, monkeypatch):
    from fastapi import HTTPException
    from app.db import connect
    from app.services import live_media as media

    _, _, cid, lid, _ = active_lesson(client, monkeypatch)
    bob = login(client, 'bob')
    uid = client.get('/api/me', headers=bob).json()['id']
    with connect() as db:
        db.execute('INSERT INTO live_members VALUES (?,?)', (cid, uid))

    async def unavailable(service, method, request):
        assert method == 'create_room'
        raise HTTPException(503, '直播媒体服务暂时不可用，请稍后重试')

    monkeypatch.setattr(media, 'call', unavailable)
    response = client.post(f'/api/live/lessons/{lid}/join', headers=bob)
    assert response.status_code == 503
    with connect() as db:
        assert db.execute('SELECT 1 FROM live_presence WHERE lesson_id=? AND user_id=?',
                          (lid, uid)).fetchone() is None


def test_unauthorized_and_ended_lesson_joins_do_not_restore_rooms(client, monkeypatch):
    _, alice, _, lid, calls = active_lesson(client, monkeypatch)
    bob = login(client, 'bob')
    calls.clear()
    assert client.post(f'/api/live/lessons/{lid}/join', headers=bob).status_code == 404
    assert calls == []
    assert client.post(f'/api/live/lessons/{lid}/end', headers=alice).status_code == 200
    calls.clear()
    assert client.post(f'/api/live/lessons/{lid}/join', headers=alice).status_code == 409
    assert calls == []


def test_capacity_reconnect_and_permission_revocation(client, monkeypatch):
    from app.db import connect
    from app.services import live_media as media
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    bob = login(client, 'bob')
    bob_id = client.get('/api/me', headers=bob).json()['id']
    alice_id = client.get('/api/me', headers=alice).json()['id']
    with connect() as db:
        db.execute('INSERT INTO live_members VALUES (?,?)', (cid, bob_id))
    original = media.settings
    monkeypatch.setattr(media, 'settings', lambda: {**original(), 'max_participants': 1})
    base = f'/api/live/lessons/{lid}'
    assert client.post(base + '/join', headers=alice).status_code == 200
    assert client.post(base + '/join', headers=bob).status_code == 409
    monkeypatch.setattr(media, 'settings', original)
    assert client.post(base + '/join', headers=bob).json()['can_speak'] is False
    assert client.patch(base + f'/members/{alice_id}', headers=bob, json={'can_share': True}).status_code == 403
    assert client.patch(base + f'/members/{bob_id}', headers=alice, json={'can_speak': True, 'can_share': True}).status_code == 200
    permission = calls[-1][2].permission
    assert permission.can_publish and len(permission.can_publish_sources) == 4
    assert client.patch(base + f'/members/{alice_id}', headers=alice, json={'can_share': True}).status_code == 200
    assert calls[-2][2].identity == str(bob_id)
    assert list(calls[-2][2].permission.can_publish_sources) == [2, 1]
    assert client.patch(base + f'/members/{bob_id}', headers=alice, json={'can_speak': False, 'muted': True}).status_code == 200
    assert not calls[-1][2].permission.can_publish
    assert client.post(base + '/messages', headers=bob, json={'content': 'blocked'}).status_code == 403
    assert client.post(base + '/leave', headers=bob).status_code == 200
    assert calls[-1][1] == 'remove_participant'
    assert len(client.get(base + '/state', headers=alice).json()['members']) == 1


def test_stale_screen_sharer_does_not_block_a_new_share_grant(client, monkeypatch):
    from app.db import connect
    from fastapi import HTTPException
    from livekit import api
    from app.services import live_media as media

    _, alice, cid, lid, _ = active_lesson(client, monkeypatch)
    bob = login(client, 'bob')
    alice_id = client.get('/api/me', headers=alice).json()['id']
    bob_id = client.get('/api/me', headers=bob).json()['id']
    with connect() as db:
        db.execute('INSERT INTO live_members VALUES (?,?)', (cid, bob_id))
    assert client.post(f'/api/live/lessons/{lid}/join', headers=bob).status_code == 200
    with connect() as db:
        db.execute('UPDATE live_presence SET can_share=1 WHERE lesson_id=? AND user_id=?', (lid, bob_id))

    attempts = []

    async def permission(_lid, uid, speak, share):
        attempts.append((uid, speak, share))
        if uid == bob_id and not share:
            error = api.TwirpError('not_found', 'participant does not exist', status=404)
            raise HTTPException(409, '课堂音视频连接已中断') from error

    monkeypatch.setattr(media, 'permission', permission)
    response = client.patch(f'/api/live/lessons/{lid}/members/{alice_id}', headers=alice,
                            json={'can_share': True})

    assert response.status_code == 200, response.text
    assert response.json()['media_pending'] is True
    assert attempts == [(bob_id, False, False), (alice_id, True, True)]
    with connect() as db:
        assert db.execute('SELECT can_share FROM live_presence WHERE lesson_id=? AND user_id=?',
                           (lid, bob_id)).fetchone()[0] == 0
        assert db.execute('SELECT can_share FROM live_presence WHERE lesson_id=? AND user_id=?',
                           (lid, alice_id)).fetchone()[0] == 1


def test_missing_member_media_connection_saves_share_permission_for_rejoin(client, monkeypatch):
    from app.db import connect
    from fastapi import HTTPException
    from livekit import api
    from app.services import live_media as media

    _, alice, cid, lid, _ = active_lesson(client, monkeypatch)
    bob = login(client, 'bob')
    bob_id = client.get('/api/me', headers=bob).json()['id']
    with connect() as db:
        db.execute('INSERT INTO live_members VALUES (?,?)', (cid, bob_id))
    assert client.post(f'/api/live/lessons/{lid}/join', headers=bob).status_code == 200

    async def permission(*_args):
        error = api.TwirpError('not_found', 'participant does not exist', status=404)
        raise HTTPException(409, '课堂音视频连接已中断') from error

    monkeypatch.setattr(media, 'permission', permission)
    response = client.patch(f'/api/live/lessons/{lid}/members/{bob_id}', headers=alice,
                            json={'can_share': True})

    assert response.status_code == 200, response.text
    assert response.json()['media_pending'] is True
    assert response.json()['can_share'] == 1
    with connect() as db:
        assert db.execute('SELECT can_share FROM live_presence WHERE lesson_id=? AND user_id=?',
                           (lid, bob_id)).fetchone()[0] == 1


def test_people_admin_isolation_and_live_roster_freeze(client, monkeypatch):
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    people = client.get('/api/live/people', headers=admin).json()
    assert 'root' not in [person['username'] for person in people]
    assert 'manager' in [person['username'] for person in people]
    assert client.get('/api/live/people', headers=alice).status_code == 403
    with __import__('app.db', fromlist=['connect']).connect() as db:
        root = db.execute("SELECT id FROM users WHERE username='root'").fetchone()[0]
    assert client.post('/api/live/courses', headers=admin, json={'title': 'bad', 'host_id': root}).status_code == 404
    course = client.get(f'/api/live/courses/{cid}', headers=admin).json()
    unchanged = {'title': course['title'], 'description': course['description'],
                 'host_id': course['host_id'], 'member_ids': course['member_ids']}
    saved = client.patch(f'/api/live/courses/{cid}', headers=admin, json=unchanged)
    assert saved.status_code == 200, saved.text
    assert saved.json()['host_id'] == course['host_id']
    assert saved.json()['member_ids'] == course['member_ids']
    alice_id = client.get('/api/me', headers=alice).json()['id']
    bob_id = client.get('/api/me', headers=login(client, 'bob')).json()['id']
    with __import__('app.db', fromlist=['connect']).connect() as db:
        db.execute('INSERT INTO live_members VALUES (?,?)', (cid, bob_id))
    changed_members = {**unchanged, 'member_ids': []}
    assert client.patch(f'/api/live/courses/{cid}', headers=admin, json=changed_members).status_code == 409
    changed_host = {**unchanged, 'host_id': bob_id}
    assert client.patch(f'/api/live/courses/{cid}', headers=admin, json=changed_host).status_code == 409
    assert client.patch(f'/api/live/courses/{cid}', headers=admin,
        json={'title': 'frozen', 'host_id': client.get('/api/me', headers=alice).json()['id']}).status_code == 409
    assert client.delete(f'/api/live/lessons/{lid}', headers=admin).status_code == 409


def test_recording_signed_webhook_ticket_and_membership_recheck(client, monkeypatch):
    import base64
    import hashlib
    import json
    import time
    from livekit import api
    from app.db import connect
    from app.routes.live import private_path
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    base = f'/api/live/lessons/{lid}'
    assert client.post(base + '/recording', headers=alice, json={'action': 'start'}).json()['status'] == 'starting'
    assert client.post(base + '/recording', headers=alice, json={'action': 'start'}).json()['status'] == 'starting'
    starts = [call for call in calls if call[1] == 'start_room_composite_egress']
    assert len(starts) == 1
    request = starts[0][2]
    assert request.advanced.width == 1920
    assert request.advanced.height == 1080
    assert request.advanced.framerate == 30
    assert request.advanced.video_bitrate == 3500
    assert request.advanced.audio_bitrate == 128
    with connect() as db:
        row = dict(db.execute('SELECT * FROM live_recordings').fetchone())
    path = private_path('recordings', row['path'])
    path.write_bytes(b'0123456789')
    body = json.dumps({'event': 'egress_ended', 'id': 'EV_1', 'createdAt': str(int(time.time())),
        'egressInfo': {'egressId': 'EG_test', 'status': 'EGRESS_COMPLETE',
            'fileResults': [{'filename': '/out/' + row['path'], 'size': '10'}]}})
    signature = (api.AccessToken('test-key', 'a' * 32).with_sha256(
        base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()).to_jwt())
    assert client.post('/api/live/webhook', content=body).status_code == 401
    for _ in range(2):
        response = client.post('/api/live/webhook', content=body, headers={'Authorization': signature})
        assert response.status_code == 200, response.text
    rid = row['id']
    ticket = client.post(f'/api/live/recordings/{rid}/playback', headers=alice).json()['url']
    assert client.get(ticket, headers={'Range': 'bytes=2-5'}).content == b'2345'
    assert client.get(f'/api/live/recordings/{rid}/file').status_code == 401
    with connect() as db:
        db.execute('UPDATE users SET is_active=0 WHERE id=?', (client.get('/api/me', headers=alice).json()['id'],))
    assert client.get(ticket).status_code == 401


@pytest.mark.parametrize(('access_mode', 'self_enroll'), [('public', False), ('roster', True)])
def test_course_entitled_learner_is_not_removed_from_livekit_room(client, monkeypatch, access_mode, self_enroll):
    import base64
    import hashlib
    import json
    import time
    from livekit import api
    from app.db import connect
    _, _, cid, lid, calls = active_lesson(client, monkeypatch)
    bob = login(client, 'bob')
    uid = client.get('/api/me', headers=bob).json()['id']
    with connect() as db:
        db.execute('UPDATE live_courses SET access_mode=?, publication_status=? WHERE id=?',
                   (access_mode, 'published', cid))
        if self_enroll:
            db.execute('INSERT INTO course_self_enrollments(course_id,user_id) VALUES (?,?)', (cid, uid))
    assert client.post(f'/api/live/lessons/{lid}/join', headers=bob).status_code == 200
    body = json.dumps({'event': 'participant_joined', 'id': 'EV_public_learner',
        'createdAt': str(int(time.time())), 'room': {'sid': 'RM_test', 'name': f'classroom-{lid}'},
        'participant': {'sid': 'PA_test', 'identity': str(uid),
            'permission': {'canSubscribe': True, 'canPublish': False, 'canPublishData': False}}})
    signature = api.AccessToken('test-key', 'a' * 32).with_sha256(
        base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()).to_jwt()
    response = client.post('/api/live/webhook', content=body, headers={'Authorization': signature})
    assert response.status_code == 200, response.text
    assert not any(call[1] == 'remove_participant' for call in calls)


def test_recording_failure_is_visible_not_fake_success(client, monkeypatch):
    from fastapi import HTTPException
    from app.services import live_media as media
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    original = media.call
    async def fail(service, method, request):
        if method == 'list_participants':
            return await original(service, method, request)
        raise HTTPException(502, 'Egress unavailable')
    monkeypatch.setattr(media, 'call', fail)
    assert client.post(f'/api/live/lessons/{lid}/recording', headers=alice, json={'action': 'start'}).status_code == 502
    lesson = client.get(f'/api/live/lessons/{lid}', headers=alice).json()
    assert lesson['recording_status'] == 'unknown'
    assert lesson['recordings'][0]['error']
    assert client.post(f"/api/live/recordings/{lesson['recordings'][0]['id']}/playback", headers=alice).status_code == 409


def test_recording_start_signal_failure_has_actionable_host_message(client, monkeypatch):
    from app.db import connect
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    with connect() as db:
        db.execute("INSERT INTO live_recordings(lesson_id,status,path,error) VALUES (?,'failed','failed.mp4','Start signal not received')", (lid,))
    response = client.get(f'/api/live/lessons/{lid}/state', headers=alice)
    assert response.status_code == 200
    assert '共享屏幕' in response.json()['recording_error']
    assert 'Start signal not received' not in response.json()['recording_error']


def test_permission_failure_does_not_publish_grant(client, monkeypatch):
    from fastapi import HTTPException
    from app.services import live_media as media
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    uid = client.get('/api/me', headers=alice).json()['id']
    async def fail(*args):
        raise HTTPException(502, 'SFU unavailable')
    monkeypatch.setattr(media, 'permission', fail)
    assert client.patch(f'/api/live/lessons/{lid}/members/{uid}', headers=alice,
                        json={'can_share': True}).status_code == 502
    assert not client.get(f'/api/live/lessons/{lid}/state', headers=alice).json()['members'][0]['can_share']


def test_config_rejects_inline_credentials_and_unbounded_limits():
    import pytest
    from app.config import _live_config
    for value in ({'api_key': 'secret'}, {'max_participants': 51}, {'token_seconds': 301}, {'presence_seconds': 14},
                  {'url': 'https://wrong'}, {'api_url': 'https://user:secret@example.test'}):
        with pytest.raises(ValueError):
            _live_config({'live': value})


def test_screen_sharing_defaults_are_bounded_and_overridable():
    import pytest
    from app.config import _live_config
    config = {'live': {}}
    _live_config(config)
    assert config['live']['screen_share_frame_rate'] == 20
    assert config['live']['screen_share_width'] == 1920
    assert config['live']['screen_share_height'] == 1080
    assert config['live']['screen_share_max_bitrate'] == 3000000
    assert config['live']['recording_width'] == 1920
    assert config['live']['recording_height'] == 1080
    assert config['live']['recording_frame_rate'] == 30
    assert config['live']['recording_video_bitrate'] == 3500
    assert config['live']['recording_audio_bitrate'] == 128
    for value in ({'screen_share_width': 4000}, {'screen_share_height': 2160},
                  {'screen_share_frame_rate': 60}, {'screen_share_max_bitrate': 0},
                  {'recording_width': 4000}, {'recording_height': 2160},
                  {'recording_frame_rate': 60}, {'recording_video_bitrate': 20000},
                  {'recording_audio_bitrate': 1000}):
        with pytest.raises(ValueError):
            _live_config({'live': value})
    for replay in ({'crf': 17}, {'crf': 30}, {'preset': 'ultrafast'}, {'preset': []}):
        with pytest.raises(ValueError):
            _live_config({'live': {'replay': replay}})


def test_presence_expiry_evicts_before_readmission(client, monkeypatch):
    from app.db import connect
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    with connect() as db:
        db.execute('UPDATE live_presence SET seen=0 WHERE lesson_id=?', (lid,))
    assert client.post(f'/api/live/lessons/{lid}/presence', headers=alice, json={}).status_code == 409
    assert client.post(f'/api/live/lessons/{lid}/join', headers=alice).status_code == 200
    assert [call[1] for call in calls[-2:]] == ['remove_participant', 'create_room']


def test_failed_webhook_file_missing_remains_unplayable(client, monkeypatch):
    import base64, hashlib, json, time
    from livekit import api
    from app.db import connect
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    client.post(f'/api/live/lessons/{lid}/recording', headers=alice, json={'action': 'start'})
    with connect() as db:
        row = dict(db.execute('SELECT * FROM live_recordings').fetchone())
    body = json.dumps({'event': 'egress_ended', 'id': 'EV_missing', 'createdAt': str(int(time.time())),
        'egressInfo': {'egressId': 'EG_test', 'status': 'EGRESS_COMPLETE',
        'fileResults': [{'filename': '/out/' + row['path'], 'size': '10'}]}})
    token = api.AccessToken('test-key', 'a' * 32).with_sha256(base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()).to_jwt()
    assert client.post('/api/live/webhook', content=body, headers={'Authorization': token}).status_code == 200
    lesson = client.get(f'/api/live/lessons/{lid}', headers=alice).json()
    assert lesson['recording_status'] == 'failed'
    assert '私有视频文件' in lesson['recordings'][0]['error']


def test_leave_after_sdk_disconnect_clears_reservation(client, monkeypatch):
    from app.services import live_media as media
    from livekit import api
    from fastapi import HTTPException
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    async def gone(*args):
        try:
            raise api.TwirpError('not_found', 'participant gone', status=404)
        except api.TwirpError as error:
            raise HTTPException(502, 'gone') from error
    monkeypatch.setattr(media, 'call', gone)
    assert client.post(f'/api/live/lessons/{lid}/leave', headers=alice).status_code == 200
    assert client.get(f'/api/live/lessons/{lid}/state', headers=alice).json()['members'] == []


def test_likes_are_rate_limited_per_user(client, monkeypatch):
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    url = f'/api/live/lessons/{lid}/like'
    assert client.post(url, headers=alice).status_code == 200
    assert client.post(url, headers=alice).status_code == 429
    assert client.get(f'/api/live/lessons/{lid}/state', headers=alice).json()['likes'] == 1


def test_deleted_course_removes_committed_private_files(client):
    from app.db import connect
    from app.routes.live import private_path
    admin, alice, cid = create_course(client)
    lid = client.post(f'/api/live/courses/{cid}/lessons', headers=admin, json={'title': 'delete', 'starts_at': 1}).json()['id']
    client.post(f'/api/live/lessons/{lid}/materials', headers=alice, files={'file': ('notes.txt', b'private', 'text/plain')})
    with connect() as db:
        name = db.execute('SELECT path FROM live_materials').fetchone()[0]
    path = private_path('materials', name)
    assert path.is_file()
    assert client.delete(f'/api/live/courses/{cid}', headers=admin).status_code == 200
    assert not path.exists()


def test_unknown_recording_reconcile_known_failed_allows_retry(client, monkeypatch):
    from types import SimpleNamespace
    from livekit import api
    from app.db import connect
    from app.services import live_media as media
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    client.post(f'/api/live/lessons/{lid}/recording', headers=alice, json={'action': 'start'})
    with connect() as db:
        row = dict(db.execute('SELECT * FROM live_recordings').fetchone())
        db.execute("UPDATE live_recordings SET status='unknown',egress_id=NULL")
    async def reconcile(service, method, request):
        return SimpleNamespace(items=[api.EgressInfo(egress_id='EG_recovered', status=api.EgressStatus.EGRESS_FAILED,
            error='renderer failed', room_composite=api.RoomCompositeEgressRequest(
                file_outputs=[api.EncodedFileOutput(filepath='/out/' + row['path'])]))])
    monkeypatch.setattr(media, 'call', reconcile)
    response = client.post(f'/api/live/lessons/{lid}/recording', headers=alice, json={'action': 'reconcile'})
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'failed'
    with connect() as db:
        assert db.execute('SELECT egress_id FROM live_recordings').fetchone()[0] == 'EG_recovered'


def test_share_transfer_failure_preserves_revocation_and_unique_index(client, monkeypatch):
    import sqlite3
    from app.db import connect
    from app.services import live_media as media
    from fastapi import HTTPException
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    uid = client.get('/api/me', headers=alice).json()['id']
    bob = login(client, 'bob')
    bid = client.get('/api/me', headers=bob).json()['id']
    with connect() as db:
        db.execute('INSERT INTO live_members VALUES (?,?)', (cid, bid))
    client.post(f'/api/live/lessons/{lid}/join', headers=bob)
    assert client.patch(f'/api/live/lessons/{lid}/members/{uid}', headers=alice, json={'can_share': True}).status_code == 200
    count = 0
    async def partial(*args):
        nonlocal count
        count += 1
        if count == 2:
            raise HTTPException(502, 'grant failed')
    monkeypatch.setattr(media, 'permission', partial)
    assert client.patch(f'/api/live/lessons/{lid}/members/{bid}', headers=alice, json={'can_share': True}).status_code == 502
    with connect() as db:
        assert db.execute('SELECT COUNT(*) FROM live_presence WHERE can_share=1').fetchone()[0] == 0
        db.execute('UPDATE live_presence SET can_share=1 WHERE user_id=?', (uid,))
        with __import__('pytest').raises(sqlite3.IntegrityError):
            db.execute('UPDATE live_presence SET can_share=1 WHERE user_id=?', (bid,))


def test_playback_expiry_and_fresh_membership_rejection(client, monkeypatch):
    import time
    from app.db import connect
    from app.routes.live import private_path
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    bob = login(client, 'bob')
    bid = client.get('/api/me', headers=bob).json()['id']
    private_path('recordings', 'ticket-test.mp4').write_bytes(b'video')
    with connect() as db:
        db.execute('INSERT INTO live_members VALUES (?,?)', (cid, bid))
        rid = db.execute("INSERT INTO live_recordings(lesson_id,status,path) VALUES (?,'ready','ticket-test.mp4')", (lid,)).lastrowid
    result = client.post(f'/api/live/recordings/{rid}/playback', headers=bob).json()
    assert result['expires_in'] == 14400
    assert result['expires_at'] > time.time() + 14390
    assert client.get(result['url']).status_code == 200
    with connect() as db:
        db.execute('DELETE FROM live_members WHERE course_id=? AND user_id=?', (cid, bid))
    assert client.get(result['url']).status_code == 404
    with connect() as db:
        db.execute('INSERT INTO live_members VALUES (?,?)', (cid, bid))
        db.execute('UPDATE live_playback SET expires=0')
    assert client.get(result['url']).status_code == 401
    assert client.post(f'/api/live/recordings/{rid}/playback', headers=bob).status_code == 200


def test_ended_lesson_host_can_reconcile_but_not_start_stop(client, monkeypatch):
    from types import SimpleNamespace
    from livekit import api
    from app.db import connect
    from app.services import live_media as media
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    client.post(f'/api/live/lessons/{lid}/recording', headers=alice, json={'action': 'start'})
    assert client.post(f'/api/live/lessons/{lid}/end', headers=alice).status_code == 200
    with connect() as db:
        db.execute("UPDATE live_recordings SET status='unknown'")
    async def list_tasks(*args):
        return SimpleNamespace(items=[api.EgressInfo(egress_id='EG_test', status=api.EgressStatus.EGRESS_FAILED)])
    monkeypatch.setattr(media, 'call', list_tasks)
    url = f'/api/live/lessons/{lid}/recording'
    assert client.post(url, headers=alice, json={'action': 'reconcile'}).json()['status'] == 'failed'
    assert client.post(url, headers=alice, json={'action': 'start'}).status_code == 409
    assert client.post(url, headers=alice, json={'action': 'stop'}).status_code == 409
    assert client.post(url, headers=admin, json={'action': 'reconcile'}).status_code == 403


def test_mute_survives_leave_and_expired_rejoin(client, monkeypatch):
    from app.db import connect
    admin, alice, cid, lid, calls = active_lesson(client, monkeypatch)
    bob = login(client, 'bob')
    bid = client.get('/api/me', headers=bob).json()['id']
    with connect() as db:
        db.execute('INSERT INTO live_members VALUES (?,?)', (cid, bid))
    base = f'/api/live/lessons/{lid}'
    client.post(base + '/join', headers=bob)
    assert client.patch(base + f'/members/{bid}', headers=alice, json={'muted': True}).status_code == 200
    assert client.post(base + '/leave', headers=bob).status_code == 200
    assert client.post(base + '/join', headers=bob).status_code == 200
    assert client.get(base + '/state', headers=bob).json()['muted'] is True
    assert client.post(base + '/messages', headers=bob, json={'content': 'bypass'}).status_code == 403
    with connect() as db:
        db.execute('UPDATE live_presence SET seen=0 WHERE lesson_id=? AND user_id=?', (lid, bid))
    assert client.post(base + '/join', headers=bob).status_code == 200
    assert client.post(base + '/messages', headers=bob, json={'content': 'still muted'}).status_code == 403
    assert client.patch(base + f'/members/{bid}', headers=alice, json={'muted': False}).status_code == 200
    assert client.post(base + '/messages', headers=bob, json={'content': 'allowed'}).status_code == 200


@pytest.mark.parametrize('tracks', [[], [{'type': 1, 'source': 3, 'muted': True}]])
def test_recording_rejects_empty_or_muted_media_before_creating_job(client, monkeypatch, tracks):
    from livekit import api
    from app.services import live_media as media
    from app.db import connect
    _, alice, _, lid, calls = active_lesson(client, monkeypatch)
    original = media.call
    async def call(service, method, request):
        if method == 'list_participants':
            return api.ListParticipantsResponse(participants=[api.ParticipantInfo(identity='1', tracks=tracks)])
        return await original(service, method, request)
    monkeypatch.setattr(media, 'call', call)
    result = client.post(f'/api/live/lessons/{lid}/recording', headers=alice, json={'action': 'start'})
    assert result.status_code == 409
    assert '共享屏幕' in result.json()['detail']
    assert not any(item[1] == 'start_room_composite_egress' for item in calls)
    with connect() as db:
        assert db.execute('SELECT COUNT(*) FROM live_recordings').fetchone()[0] == 0


@pytest.mark.parametrize(('remote', 'expected'), [('EGRESS_STARTING', 'starting'), ('EGRESS_ACTIVE', 'recording'), ('EGRESS_ENDING', 'stopping')])
def test_recording_reconcile_preserves_actual_lifecycle(client, monkeypatch, remote, expected):
    from livekit import api
    from app.services import live_media as media
    _, alice, _, lid, _ = active_lesson(client, monkeypatch)
    url = f'/api/live/lessons/{lid}/recording'
    client.post(url, headers=alice, json={'action': 'start'})
    async def call(*args):
        return api.ListEgressResponse(items=[api.EgressInfo(egress_id='EG_test', status=api.EgressStatus.Value(remote))])
    monkeypatch.setattr(media, 'call', call)
    result = client.post(url, headers=alice, json={'action': 'reconcile'})
    assert result.json()['status'] == expected


def test_recording_complete_requires_matching_nonempty_output(client, monkeypatch):
    from livekit import api
    from app.services import live_media as media
    from app.routes.live import private_path
    from app.db import connect
    _, alice, _, lid, _ = active_lesson(client, monkeypatch)
    url = f'/api/live/lessons/{lid}/recording'
    client.post(url, headers=alice, json={'action': 'start'})
    with connect() as db:
        row = dict(db.execute('SELECT * FROM live_recordings').fetchone())
    private_path('recordings', row['path']).write_bytes(b'partial')
    async def call(*args):
        return api.ListEgressResponse(items=[api.EgressInfo(egress_id='EG_test', status=api.EgressStatus.EGRESS_COMPLETE)])
    monkeypatch.setattr(media, 'call', call)
    assert client.post(url, headers=alice, json={'action': 'reconcile'}).json()['status'] == 'failed'


def test_chrome_start_timeout_names_recorder_not_classroom_network():
    from app.services.live import recording_error_message
    message = recording_error_message('failed to launch chrome: websocket url timeout reached')
    assert '启动' in message and '录制' in message
    assert '网络' not in message


def test_recording_start_deadline_requests_stop_once_without_duplicate_recorder(client, monkeypatch):
    import time
    from livekit import api
    from app.services import live_media as media
    _, alice, _, lid, _ = active_lesson(client, monkeypatch)
    url = f'/api/live/lessons/{lid}/recording'
    client.post(url, headers=alice, json={'action': 'start'})
    stops = []
    async def call(service, method, request):
        if method == 'stop_egress':
            stops.append(request.egress_id)
            return api.EgressInfo(egress_id='EG_test', status=api.EgressStatus.EGRESS_ENDING)
        assert method == 'list_egress'
        return api.ListEgressResponse(items=[api.EgressInfo(egress_id='EG_test',
            status=api.EgressStatus.EGRESS_STARTING, started_at=int((time.time()-180)*1e9))])
    monkeypatch.setattr(media, 'call', call)
    for _ in range(2):
        assert client.post(url, headers=alice, json={'action': 'reconcile'}).json()['status'] == 'stopping'
    assert stops == ['EG_test']


def test_recording_stop_honors_immediate_failure_instead_of_waiting_for_callback(client, monkeypatch):
    from livekit import api
    from app.services import live_media as media
    _, alice, _, lid, _ = active_lesson(client, monkeypatch)
    url = f'/api/live/lessons/{lid}/recording'
    client.post(url, headers=alice, json={'action': 'start'})
    async def call(*args):
        return api.EgressInfo(egress_id='EG_test', status=api.EgressStatus.EGRESS_FAILED, error='Start signal not received')
    monkeypatch.setattr(media, 'call', call)
    assert client.post(url, headers=alice, json={'action': 'stop'}).json()['status'] == 'failed'


def test_user_cancel_during_start_is_not_reported_as_recorder_failure(client, monkeypatch):
    from livekit import api
    from app.services import live_media as media
    _, alice, _, lid, _ = active_lesson(client, monkeypatch)
    url = f'/api/live/lessons/{lid}/recording'
    client.post(url, headers=alice, json={'action': 'start'})
    original = media.call
    async def call(service, method, request):
        if method == 'stop_egress':
            return api.EgressInfo(egress_id='EG_test', status=api.EgressStatus.EGRESS_ABORTED, error='Start signal not received')
        return await original(service, method, request)
    monkeypatch.setattr(media, 'call', call)
    assert client.post(url, headers=alice, json={'action': 'stop'}).json()['status'] == 'cancelled'
    result = client.get(f'/api/live/lessons/{lid}', headers=alice).json()
    assert result['recordings'][0]['error'] == ''


def test_cancel_intent_survives_ending_progress_before_aborted_result(client, monkeypatch):
    from livekit import api
    from app.services import live_media as media
    _, alice, _, lid, _ = active_lesson(client, monkeypatch)
    url = f'/api/live/lessons/{lid}/recording'
    client.post(url, headers=alice, json={'action': 'start'})
    status = api.EgressStatus.EGRESS_ENDING
    async def call(service, method, request):
        info = api.EgressInfo(egress_id='EG_test', status=status, error='Start signal not received' if status == api.EgressStatus.EGRESS_ABORTED else '')
        return api.ListEgressResponse(items=[info]) if method == 'list_egress' else info
    monkeypatch.setattr(media, 'call', call)
    assert client.post(url, headers=alice, json={'action': 'stop'}).json()['status'] == 'stopping'
    assert client.post(url, headers=alice, json={'action': 'reconcile'}).json()['status'] == 'stopping'
    status = api.EgressStatus.EGRESS_ABORTED
    assert client.post(url, headers=alice, json={'action': 'reconcile'}).json()['status'] == 'cancelled'


@pytest.mark.parametrize(('quality', 'width', 'height', 'bitrate'), [
    ('480p', 854, 480, 1000), ('720p', 1280, 720, 2000), ('1080p', 1920, 1080, 3500),
])
def test_host_selects_recording_quality(client, monkeypatch, quality, width, height, bitrate):
    from app.db import connect
    admin, host, cid, lid, calls = active_lesson(client, monkeypatch)
    response = client.post(f'/api/live/lessons/{lid}/recording', headers=host,
                           json={'action': 'start', 'quality': quality})
    assert response.status_code == 200, response.text
    request = next(call[2] for call in calls if call[1] == 'start_room_composite_egress')
    assert (request.advanced.width, request.advanced.height, request.advanced.video_bitrate) == (width, height, bitrate)
    with connect() as db:
        assert db.execute('SELECT quality FROM live_recordings').fetchone()[0] == quality
    record = client.get(f'/api/live/lessons/{lid}', headers=host).json()['recordings'][0]
    assert record['quality'] == quality


def test_recording_rejects_unknown_quality_before_starting(client, monkeypatch):
    admin, host, cid, lid, calls = active_lesson(client, monkeypatch)
    response = client.post(f'/api/live/lessons/{lid}/recording', headers=host,
                           json={'action': 'start', 'quality': '4k'})
    assert response.status_code == 422
    assert not any(call[1] == 'start_room_composite_egress' for call in calls)


def test_manager_deletes_completed_recording_and_revokes_playback(client, monkeypatch):
    from app.db import connect
    from app.routes.live import private_path
    admin, host, cid, lid, calls = active_lesson(client, monkeypatch)
    with connect() as db:
        rid = db.execute("INSERT INTO live_recordings(lesson_id,status,path) VALUES (?,'ready','delete-me.mp4')", (lid,)).lastrowid
    path = private_path('recordings', 'delete-me.mp4')
    path.write_bytes(b'recorded video')
    ticket = client.post(f'/api/live/recordings/{rid}/playback', headers=host).json()['url']
    assert client.delete(f'/api/live/recordings/{rid}', headers=host).status_code == 403
    assert client.delete(f'/api/live/recordings/{rid}', headers=admin).status_code == 200
    assert not path.exists()
    assert client.get(ticket).status_code == 401
    with connect() as db:
        assert db.execute('SELECT COUNT(*) FROM live_playback WHERE recording_id=?', (rid,)).fetchone()[0] == 0
    assert client.get(f'/api/live/lessons/{lid}', headers=host).json()['recordings'] == []


def test_recording_delete_requires_course_management_and_terminal_state(client, monkeypatch):
    from app.db import connect
    from app.services.security import hash_password
    admin, host, cid, lid, calls = active_lesson(client, monkeypatch)
    with connect() as db:
        db.execute("INSERT INTO users(username,password,is_admin) VALUES (?,?,1)", ('other-manager', hash_password('password123')))
        db.execute("INSERT INTO admin_permissions SELECT id,'courses' FROM users WHERE username='other-manager'")
        rid = db.execute("INSERT INTO live_recordings(lesson_id,status,path) VALUES (?,'recording','active.mp4')", (lid,)).lastrowid
    other = login(client, 'other-manager')
    assert client.delete(f'/api/live/recordings/{rid}', headers=other).status_code == 409
    assert client.delete(f'/api/live/recordings/{rid}', headers=admin).status_code == 409


def test_live_recording_quality_migration_preserves_existing_records():
    import sqlite3
    from app.services.live_schema import initialize_live
    db = sqlite3.connect(':memory:')
    try:
        db.execute("CREATE TABLE live_recordings(id INTEGER PRIMARY KEY,lesson_id INTEGER,egress_id TEXT UNIQUE,status TEXT,path TEXT,error TEXT DEFAULT '')")
        db.execute("INSERT INTO live_recordings VALUES (1,7,'EG_old','ready','old.mp4','')")
        initialize_live(db)
        initialize_live(db)
        assert db.execute('SELECT id,status,path,quality FROM live_recordings').fetchone() == (1, 'ready', 'old.mp4', '')
    finally:
        db.close()


def test_recording_preset_overrides_are_used_and_invalid_config_is_rejected(monkeypatch):
    from app.config import _live_config
    from app.services import live_media as media
    config = {'live': {'recording_presets': {'720p': {'video_bitrate': 3200}}}}
    _live_config(config)
    values = config['live']
    monkeypatch.setattr(media, 'settings', lambda: values)
    assert media.recording_profile('720p') == {'width': 1280, 'height': 720, 'video_bitrate': 3200}
    assert media.recording_profile() == {'width': 1920, 'height': 1080, 'video_bitrate': 3500}
    for presets in [[], {'4k': {}}, {'720p': {'width': '1280'}}, {'720p': {'video_bitrate': 0}}]:
        with pytest.raises(ValueError, match='recording_presets'):
            _live_config({'live': {'recording_presets': presets}})


@pytest.mark.parametrize('username,password', [('manager', 'password123'), ('root', 'root')])
def test_administrator_recording_ticket_uses_current_module_grants(client, monkeypatch, username, password):
    from app.db import connect
    from app.routes.live import private_path
    from test_admin_permissions import login as account_login
    _, _, cid, lid, _ = active_lesson(client, monkeypatch)
    headers = account_login(client, username, password)
    uid = client.get('/api/me', headers=headers).json()['id']
    private_path('recordings', 'admin-ticket.mp4').write_bytes(b'admin recording')
    with connect() as db:
        db.execute("UPDATE live_courses SET publication_status='draft',host_id=(SELECT id FROM users WHERE username='alice') WHERE id=?", (cid,))
        rid = db.execute("INSERT INTO live_recordings(lesson_id,status,path) VALUES (?,'ready','admin-ticket.mp4')", (lid,)).lastrowid
    response = client.post(f'/api/live/recordings/{rid}/playback', headers=headers)
    assert response.status_code == 200, response.text
    ticket = response.json()['url']
    assert client.get(ticket).content == b'admin recording'
    with connect() as db:
        db.execute('DELETE FROM admin_permissions WHERE user_id=?', (uid,))
    assert client.get(ticket).status_code == (200 if username == 'root' else 404)


def test_livekit_join_rechecks_administrator_module_grants(client, monkeypatch):
    import base64
    import hashlib
    import json
    import time
    from livekit import api
    from app.db import connect
    manager, _, cid, lid, calls = active_lesson(client, monkeypatch)
    uid = client.get('/api/me', headers=manager).json()['id']
    assert client.post(f'/api/live/lessons/{lid}/join', headers=manager).status_code == 200
    def joined(event_id):
        body = json.dumps({'event': 'participant_joined', 'id': event_id,
            'createdAt': str(int(time.time())), 'room': {'sid': 'RM_test', 'name': f'classroom-{lid}'},
            'participant': {'sid': 'PA_test', 'identity': str(uid),
                'permission': {'canSubscribe': True, 'canPublish': False, 'canPublishData': False}}})
        signature = api.AccessToken('test-key', 'a' * 32).with_sha256(
            base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()).to_jwt()
        return client.post('/api/live/webhook', content=body, headers={'Authorization': signature})
    assert joined('EV_admin_granted').status_code == 200
    assert not any(call[1] == 'remove_participant' for call in calls)
    with connect() as db:
        db.execute('DELETE FROM admin_permissions WHERE user_id=?', (uid,))
    assert joined('EV_admin_revoked').status_code == 200
    assert any(call[1] == 'remove_participant' for call in calls)
