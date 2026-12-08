"""Question replacement history and private stage introduction speech."""
import json
import pytest
from test_system import client, login
from test_presentations import prepare_intro, upload


def test_replaced_professional_question_retains_both_questions_in_draw_order(client, monkeypatch):
    from app.services import question_bank
    headers = login(client, 'alice')
    iid = client.post('/api/interviews', headers=headers).json()['id']
    prepare_intro(client, iid, headers)
    monkeypatch.setattr(question_bank, 'choose_question', lambda db, category, subject: {'content': f'Question for {subject}'})
    first = client.post(f'/api/interviews/{iid}/professional-question', headers=headers, json={'subject': 'data_structures'})
    expected = [{'question': 'Question for data_structures', 'subject': 'data_structures'}]
    assert first.json()['answers'][1]['question_history'] == expected
    replaced = client.post(f'/api/interviews/{iid}/professional-question', headers=headers, json={'subject': 'operating_systems'})
    expected.append({'question': 'Question for operating_systems', 'subject': 'operating_systems'})
    assert replaced.json()['answers'][1]['question_history'] == expected
    assert client.post(f'/api/interviews/{iid}/professional-question', headers=headers, json={'subject': 'computer_networks'}).status_code == 409
    client.post(f'/api/interviews/{iid}/stop', headers=headers)
    assert client.get(f'/api/interviews/{iid}', headers=headers).json()['answers'][1]['question_history'] == expected


@pytest.mark.parametrize('choices', [0, 1, 2])
def test_v10_history_migration_preserves_only_known_saved_questions(client, choices):
    from app.db import connect, initialize, SCHEMA_VERSION
    headers = login(client, 'alice')
    iid = client.post('/api/interviews', headers=headers).json()['id']
    with connect() as db:
        db.execute('ALTER TABLE answers DROP COLUMN question_history')
        db.execute("UPDATE answers SET question='Only surviving question',subject='operating_systems',question_choices=? WHERE interview_id=? AND stage=2", (choices, iid))
        db.execute('PRAGMA user_version=10')
    initialize()
    expected = [{'question': 'Only surviving question', 'subject': 'operating_systems'}] if choices else []
    assert client.get(f'/api/interviews/{iid}', headers=headers).json()['answers'][1]['question_history'] == expected
    initialize()
    with connect() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == SCHEMA_VERSION > 10
        assert json.loads(db.execute('SELECT question_history FROM answers WHERE interview_id=? AND stage=2', (iid,)).fetchone()[0]) == expected



def test_admin_can_select_browser_speech_preset(client):
    headers = login(client, 'manager')
    response = client.patch('/api/admin/model-settings', headers=headers,
                            json={'speech': {'preset': 'zh_male_calm'}})
    assert response.status_code == 200
    assert response.json()['services']['speech']['preset'] == 'zh_male_calm'
    assert client.get('/api/speech-settings').json()['preset'] == 'zh_male_calm'
    services = response.json()['services']
    assert set(services) == {'interview', 'trends', 'speech'}
