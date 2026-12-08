"""Ending an interview only saves user-authored answers and recordings."""
from test_system import client, login
from test_presentations import prepare_intro, draw_questions


def test_stop_preserves_answer_and_has_no_review_endpoint(client):
    headers = login(client, 'alice')
    iid = client.post('/api/interviews', headers=headers).json()['id']
    prepare_intro(client, iid, headers)
    draw_questions(client, iid, headers)
    assert client.put(f'/api/interviews/{iid}/answers/2', headers=headers,
                      json={'answer_text': '提前结束前保存'}).status_code == 200
    stopped = client.post(f'/api/interviews/{iid}/stop', headers=headers)
    assert stopped.json()['status'] == 'finished'
    assert stopped.json()['answers'][1]['answer_text'] == '提前结束前保存'
    assert 'feedback' not in stopped.json()
    assert client.post(f'/api/interviews/{iid}/finish', headers=headers).status_code == 404
