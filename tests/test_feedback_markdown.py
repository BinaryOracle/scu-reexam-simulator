"""Legacy review content is retained internally but never exposed by interview APIs."""
from test_system import client, login


def test_legacy_feedback_is_not_returned_to_users(client):
    headers = login(client, 'alice')
    iid = client.post('/api/interviews', headers=headers).json()['id']
    from app.db import connect
    with connect() as db:
        db.execute('UPDATE interviews SET feedback=? WHERE id=?', ('legacy private review', iid))
    detail = client.get(f'/api/interviews/{iid}', headers=headers).json()
    assert 'feedback' not in detail
    assert 'feedback_html' not in detail
    assert 'has_feedback' not in client.get('/api/interviews', headers=headers).json()[0]
