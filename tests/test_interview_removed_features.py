"""The interview keeps recordings and expert questions without transcription or AI reviews."""
from test_system import client, login


def test_transcription_and_feedback_endpoints_are_removed(client):
    headers = login(client, 'alice')
    iid = client.post('/api/interviews', headers=headers).json()['id']

    assert client.post(f'/api/interviews/{iid}/answers/1/transcribe', headers=headers).status_code == 404
    assert client.post(f'/api/interviews/{iid}/answers/1/live-transcribe', headers=headers).status_code == 404
    assert client.post(f'/api/interviews/{iid}/recordings/transcribe', headers=headers).status_code in (404, 405)
    assert client.post(f'/api/interviews/{iid}/finish', headers=headers).status_code == 404


def test_interview_detail_omits_transcripts_and_feedback_but_keeps_recording_metadata(client):
    headers = login(client, 'alice')
    iid = client.post('/api/interviews', headers=headers).json()['id']

    detail = client.get(f'/api/interviews/{iid}', headers=headers).json()

    assert 'feedback' not in detail
    assert 'feedback_html' not in detail
    assert 'transcript' not in detail['answers'][0]
    assert 'answer_text' in detail['answers'][0]
    assert all('transcript' not in recording for recording in detail['recordings'])


def test_model_settings_offer_browser_voice_presets_without_asr_or_tts(client):
    headers = login(client, 'manager')

    settings = client.get('/api/admin/model-settings', headers=headers).json()

    assert set(settings['services']) == {'interview', 'trends', 'speech'}
    assert settings['services']['speech']['preset'] == 'zh_female_clear'
    assert client.patch('/api/admin/model-settings', headers=headers,
                        json={'speech': {'preset': 'zh_male_calm'}}).status_code == 200


def test_legacy_speech_settings_are_rejected_and_preset_validation_is_atomic(client):
    headers = login(client, 'manager')
    before = client.get('/api/admin/model-settings', headers=headers).json()
    for patch in ({'tts': {'model': 'old-model'}}, {'asr': {'model': 'old-model'}},
                  {'speech': {'preset': 'unknown'}}, {'interview': {'voice': 'old-voice'}}):
        assert client.patch('/api/admin/model-settings', headers=headers, json=patch).status_code == 422
        assert client.get('/api/admin/model-settings', headers=headers).json() == before


def test_historical_text_migrates_once_without_reintroducing_transcription(client):
    from app.db import connect, initialize, SCHEMA_VERSION
    headers = login(client, 'alice')
    iid = client.post('/api/interviews', headers=headers).json()['id']
    with connect() as db:
        db.execute('ALTER TABLE answers DROP COLUMN answer_text')
        db.execute("UPDATE answers SET transcript='历史回答' WHERE interview_id=? AND stage=1", (iid,))
        db.execute('PRAGMA user_version=62')
    initialize()
    with connect() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == SCHEMA_VERSION == 63
        assert db.execute('SELECT answer_text FROM answers WHERE interview_id=? AND stage=1', (iid,)).fetchone()[0] == '历史回答'
        db.execute("UPDATE answers SET answer_text='手动修改后' WHERE interview_id=? AND stage=1", (iid,))
    initialize()
    answer = client.get(f'/api/interviews/{iid}', headers=headers).json()['answers'][0]
    assert answer['answer_text'] == '手动修改后'
    assert 'transcript' not in answer
