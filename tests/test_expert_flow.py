"""PPT-first expert questioning without transcription, review, or server TTS."""
from pathlib import Path
from fastapi import HTTPException
import pytest
from test_system import client, login
from test_presentations import prepare_intro, draw_questions


def ready(client, monkeypatch):
    from app.services import ai
    headers = login(client, 'alice')
    iid = client.post('/api/interviews', headers=headers).json()['id']
    prepare_intro(client, iid, headers)
    draw_questions(client, iid, headers)
    return headers, iid


def test_expert_question_uses_candidate_ppt_without_audio_or_transcription(client, monkeypatch):
    from app.services import ai
    headers, iid = ready(client, monkeypatch)
    calls = []
    monkeypatch.setattr(ai, 'chat', lambda prompt, **kwargs: calls.append((prompt, kwargs)) or 'Your research project uses which isolation strategy?')
    response = client.post(f'/api/interviews/{iid}/teacher-question', headers=headers)
    assert response.status_code == 200, response.text
    prompt, kwargs = calls[0]
    assert 'Research project' in prompt and 'Self introduction' in prompt
    assert 'PPT' in kwargs['system'] and '第一' in kwargs['system'] and '不可信' in kwargs['system']
    assert len([part for part in kwargs['media'] if part['type'] == 'image_url']) == 2
    assert all(part['type'] != 'input_audio' for part in kwargs['media'])
    result = client.get(f'/api/interviews/{iid}', headers=headers).json()
    assert len(result['answers']) == 5 and 'feedback' not in result
    assert client.post(f'/api/interviews/{iid}/teacher-question', headers=headers).json() == response.json()
    assert len(calls) == 1


def test_question_model_request_does_not_hold_sqlite_write_lock_and_allows_audio_checkpoint(client, monkeypatch, tmp_path):
    from app.services import ai
    from app.db import connect
    headers, iid = ready(client, monkeypatch)
    def chat(prompt, **kwargs):
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('UPDATE interviews SET title=? WHERE id=?', ('while AI is waiting', iid))
            db.execute("UPDATE answers SET answer_text='文字回答' WHERE interview_id=? AND stage=4", (iid,))
            db.execute('INSERT INTO interview_recordings(id,interview_id,created,digest) VALUES (?,?,?,?)', ('live-checkpoint', iid, 1, 'new-digest'))
        return '请解释你的项目设计'
    monkeypatch.setattr(ai, 'chat', chat)
    result = client.post(f'/api/interviews/{iid}/teacher-question', headers=headers)
    assert result.status_code == 200, result.text


@pytest.mark.parametrize('change', ['deleted', 'deadline', 'presentation', 'question'])
def test_question_rejects_results_when_source_or_interview_is_invalidated(client, monkeypatch, change):
    from app.services import ai, interview_clock
    from app.db import connect
    headers, iid = ready(client, monkeypatch)
    item = client.get(f'/api/interviews/{iid}', headers=headers).json()
    def chat(prompt, **kwargs):
        if change == 'deadline':
            monkeypatch.setattr(interview_clock, 'timestamp', lambda: item['deadline_at'])
        elif change == 'deleted':
            assert client.delete(f'/api/interviews/{iid}', headers=headers).status_code == 204
        else:
            with connect() as db:
                if change == 'presentation':
                    source = Path(db.execute('SELECT directory FROM presentations WHERE interview_id=?', (iid,)).fetchone()[0]) / 'source.pdf'
                    source.write_bytes(source.read_bytes() + b'\n% changed')
                else:
                    db.execute("UPDATE answers SET question='Changed question' WHERE interview_id=? AND stage=2", (iid,))
        return '不应保存的问题'
    monkeypatch.setattr(ai, 'chat', chat)
    result = client.post(f'/api/interviews/{iid}/teacher-question', headers=headers)
    assert result.status_code == (404 if change == 'deleted' else 409), result.text
    if change != 'deleted':
        assert len(client.get(f'/api/interviews/{iid}', headers=headers).json()['answers']) == 4
