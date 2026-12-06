"""The high-frequency template collection reuses the PDF's canonical questions."""
import json
from pathlib import Path

from test_system import client, login
from test_coding import _judge, _solve


STAGE_ID = 'high-frequency-templates'
ASSETS = Path('app/assets/coding')


def expected_keys():
    inventory = json.loads((ASSETS / 'source-inventory.json').read_text())
    return list(dict.fromkeys(key for section in inventory['template_sections']
                             for key in section['question_keys']))


def test_template_card_lists_all_pdf_questions_in_order(client):
    from app.db import connect

    alice = login(client, 'alice')
    home = client.get('/api/coding/home', headers=alice).json()
    card = next((stage for stage in home['stages'] if stage['id'] == STAGE_ID), None)
    assert card is not None, 'The template PDF needs its own collection card'
    assert card['title'] == '高频模版题单'
    assert card['total'] == len(expected_keys()) == 117
    listed = []
    for page in range(1, 7):
        response = client.get('/api/coding/questions', headers=alice,
                              params={'stage_id': STAGE_ID, 'page': page, 'page_size': 20})
        assert response.status_code == 200, response.text
        assert response.json()['total'] == 117
        listed.extend(item['id'] for item in response.json()['items'])
    with connect() as db:
        original_ids = [db.execute('SELECT id FROM coding_questions WHERE source_key=?',
                                   (key,)).fetchone()[0] for key in expected_keys()]
    assert listed == original_ids


def test_template_memberships_preserve_questions_progress_and_admin_changes(client, monkeypatch):
    from app.db import connect
    from app.services.coding_schema import initialize_coding

    alice = login(client, 'alice')
    with connect() as db:
        before = [tuple(row) for row in db.execute('SELECT * FROM coding_questions ORDER BY id')]
        # Exercise the upgrade path against an existing catalog with no template card.
        db.execute('DELETE FROM coding_stages WHERE id=?', (STAGE_ID,))
        initialize_coding(db)
        assert [tuple(row) for row in db.execute('SELECT * FROM coding_questions ORDER BY id')] == before
        assert db.execute('SELECT COUNT(*) FROM coding_stage_questions WHERE stage_id=?',
                          (STAGE_ID,)).fetchone()[0] == 117
        db.execute('UPDATE coding_stages SET description=? WHERE id=?',
                   ('集中练习经典模版与常见考点；与原题单共用题目和学习进度。', STAGE_ID))
        initialize_coding(db)
        assert db.execute('SELECT description FROM coding_stages WHERE id=?',
                          (STAGE_ID,)).fetchone()[0] == '集中练习经典模版与常见考点。'
        qid = db.execute("SELECT id FROM coding_questions WHERE source_key='template-2-0'").fetchone()[0]
        db.execute('UPDATE coding_stages SET title=?,description=?,active=0 WHERE id=?',
                   ('管理员修订', '管理员自定义题单说明', STAGE_ID))
        initialize_coding(db)
        assert tuple(db.execute('SELECT title,active FROM coding_stages WHERE id=?',
                                (STAGE_ID,)).fetchone()) == ('管理员修订', 0)
        assert db.execute('SELECT description FROM coding_stages WHERE id=?',
                          (STAGE_ID,)).fetchone()[0] == '管理员自定义题单说明'
        assert [tuple(row) for row in db.execute('SELECT * FROM coding_questions ORDER BY id')] == before
        assert db.execute('SELECT COUNT(*) FROM coding_stage_questions WHERE stage_id=?',
                          (STAGE_ID,)).fetchone()[0] == 117
        db.execute('UPDATE coding_stages SET active=1 WHERE id=?', (STAGE_ID,))
    before_progress = client.get('/api/coding/home', headers=alice).json()['progress']
    _judge(monkeypatch)
    _solve(client, alice, qid)
    home = client.get('/api/coding/home', headers=alice).json()
    card = next(stage for stage in home['stages'] if stage['id'] == STAGE_ID)
    assert (card['total'], card['solved']) == (117, 1)
    assert home['progress']['total'] == before_progress['total']
    assert home['progress']['solved'] == before_progress['solved'] + 1
    with connect() as db:
        db.execute('UPDATE coding_questions SET active=0 WHERE id=?', (qid,))
    hidden = client.get('/api/coding/questions', headers=alice,
                        params={'stage_id': STAGE_ID}).json()
    assert hidden['total'] == 116
