"""Existing public questions can belong to more than one practice stage."""
from test_system import client, login
from test_coding import _question, _stage


def test_admin_filters_and_adds_existing_question_without_moving_its_primary_stage(client):
    from app.db import connect

    admin, learner = login(client, 'manager'), login(client, 'alice')
    original = _stage(client, admin, '原归属阶段')
    target = _stage(client, admin, '专题题单')
    another = _stage(client, admin, '其他阶段')
    first = _question(client, admin, original, official=True, title='双指针求和', topic='双指针')
    second = _question(client, admin, original, official=True, title='滑动窗口', topic='双指针')
    _question(client, admin, another, official=True, title='字符串匹配', topic='字符串')

    filtered = client.get(f"/api/admin/coding/stages/{target['id']}/questions?q=双指针&source_stage_id={original['id']}&page_size=1",
                          headers=admin)
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()['total'] == 2
    assert len(filtered.json()['items']) == 1
    assert filtered.json()['items'][0]['id'] in {first['id'], second['id']}
    assert filtered.json()['items'][0]['in_stage'] is False
    assert filtered.json()['items'][0]['primary_stage_title'] == original['title']

    added = client.post(f"/api/admin/coding/stages/{target['id']}/questions", headers=admin,
                        json={'question_ids': [first['id'], second['id']]})
    assert added.status_code == 200, added.text
    assert added.json()['added'] == 2
    duplicate = client.post(f"/api/admin/coding/stages/{target['id']}/questions", headers=admin,
                            json={'question_ids': [first['id']]})
    assert duplicate.status_code == 200 and duplicate.json()['added'] == 0
    target_list = client.get(f"/api/admin/coding/stages/{target['id']}/questions?q=双指针", headers=admin).json()
    assert next(item for item in target_list['items'] if item['id'] == first['id'])['in_stage'] is True
    with connect() as db:
        assert db.execute('SELECT stage_id FROM coding_questions WHERE id=?', (first['id'],)).fetchone()[0] == original['id']
        assert db.execute('SELECT COUNT(*) FROM coding_stage_questions WHERE stage_id=? AND question_id=?',
                          (target['id'], first['id'])).fetchone()[0] == 1

    removed = client.delete(f"/api/admin/coding/stages/{target['id']}/questions/{first['id']}", headers=admin)
    assert removed.status_code == 204
    assert client.get(f"/api/coding/questions?stage_id={original['id']}", headers=learner).json()['total'] == 2
    assert client.get(f"/api/coding/questions?stage_id={target['id']}", headers=learner).json()['total'] == 1
    assert client.delete(f"/api/admin/coding/stages/{original['id']}/questions/{first['id']}",
                         headers=admin).status_code == 409
    assert client.get(f"/api/admin/coding/stages/{target['id']}/questions", headers=learner).status_code == 403
