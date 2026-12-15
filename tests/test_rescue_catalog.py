"""Collection imports reuse question identity, visibility and learner progress."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from test_system import client, login
from test_coding import _stage, _question, _judge, _solve


def test_reference_collection_shares_progress_without_duplicate_global_counts(client, monkeypatch):
    from app.db import connect
    admin, alice = login(client, 'manager'), login(client, 'alice')
    primary, collection = _stage(client, admin, '原题单'), _stage(client, admin, '引用题单')
    public = _question(client, admin, primary, official=True)
    private = _question(client, admin, primary)
    _judge(monkeypatch)
    _solve(client, alice, public['id'])
    before = client.get('/api/coding/home', headers=alice).json()['progress']
    with connect() as db:
        for position, item in enumerate((private, public)):
            db.execute('INSERT INTO coding_stage_questions(stage_id,question_id,position) VALUES (?,?,?)', (collection['id'], item['id'], position))
        # A primary question may also be explicitly referenced in its own collection.
        db.execute('INSERT INTO coding_stage_questions(stage_id,question_id,position) VALUES (?,?,?)', (primary['id'], public['id'], 0))
    listed = client.get('/api/coding/questions', headers=alice, params={'stage_id': collection['id']}).json()
    assert listed['total'] == 1
    assert listed['items'][0]['id'] == public['id']
    assert listed['items'][0]['solved'] is True
    assert client.get('/api/coding/questions', headers=alice, params={'stage_id': primary['id']}).json()['total'] == 1
    home = client.get('/api/coding/home', headers=alice).json()
    assert home['progress'] == before
    stage = next(s for s in home['stages'] if s['id'] == collection['id'])
    assert (stage['total'], stage['solved']) == (1, 1)
    with connect() as db:
        db.execute('UPDATE coding_stages SET active=0 WHERE id=?', (primary['id'],))
    assert client.get('/api/coding/questions', headers=alice, params={'stage_id': collection['id']}).json()['total'] == 0
    with connect() as db:
        db.execute('DELETE FROM coding_stages WHERE id=?', (collection['id'],))
        assert db.execute('SELECT 1 FROM coding_questions WHERE id=?', (public['id'],)).fetchone()
        assert not db.execute('SELECT 1 FROM coding_stage_questions WHERE stage_id=?', (collection['id'],)).fetchone()


def test_import_is_idempotent_and_markdown_preserves_all_pdf_occurrences(client):
    from app.db import connect
    from app.services.rescue_catalog import import_collection, load_manifest, render_markdown
    manifest = load_manifest()
    with connect() as db:
        before = db.execute('SELECT COUNT(*) FROM coding_questions').fetchone()[0]
        first = import_collection(db, manifest, course_title='算法第一课：从读懂题目到独立解题')
        after = db.execute('SELECT COUNT(*) FROM coding_questions').fetchone()[0]
        second = import_collection(db, manifest, course_title='算法第一课：从读懂题目到独立解题')
        assert first['total'] == 232
        assert after - before == len(first['created'])
        assert second['created'] == []
        assert second['question_ids'] == first['question_ids']
        assert db.execute("SELECT COUNT(*) FROM coding_stage_questions WHERE stage_id='exam-rescue'").fetchone()[0] == 232
        assert db.execute('SELECT COUNT(*) FROM coding_questions').fetchone()[0] == after
        assert db.execute("SELECT title FROM coding_stages WHERE id='algorithm-book'").fetchone()[0] == '算法第一课：从读懂题目到独立解题'
        assert db.execute("SELECT description FROM coding_stages WHERE id='algorithm-book'").fetchone()[0] == '用典型题目练习读题分析、算法选择与代码实现。'
    body = render_markdown(manifest, first['question_ids'])
    assert body.count('[开始练习]') == 361
    assert body.count('### ') == 54
    assert '| [P1098](https://www.luogu.com.cn/problem/P1098) | 字符串的展开 |' in body
    assert '| [P1056](https://www.luogu.com.cn/problem/P1056) | 排座椅 |' in body
    assert len(manifest['tracks']) == 2
    for pid, qid in first['question_ids'].items():
        assert f'/#view=coding/question/{qid}' in body


def test_import_ambiguity_stops_before_any_collection_write(client):
    from app.db import connect
    from app.services.rescue_catalog import import_collection
    admin = login(client, 'manager')
    stage = _stage(client, admin)
    for _ in range(2):
        _question(client, admin, stage, official=True, judge_mode='luogu', remote_problem_id='P1000')
    manifest = {'tracks': [{'groups': [{'title': '基础', 'questions': [{'id': 'P1000', 'title': '题目'}]}]}]}
    with connect() as db:
        with pytest.raises(ValueError, match='多个公开记录'):
            import_collection(db, manifest, course_title='算法第一课')
        assert not db.execute("SELECT 1 FROM coding_stages WHERE id='exam-rescue'").fetchone()


def test_cli_updates_only_existing_markdown_asset_and_dry_run_writes_nothing(client):
    from app.db import connect
    from app.config import load_config
    admin = login(client, 'manager')
    course = client.post('/api/courses', headers=admin, json={'title': '测试录播课程', 'publication_status': 'draft'}).json()
    lesson = client.post(f"/api/courses/sections/{course['sections'][0]['id']}/lessons", headers=admin,
                         json={'title': '第二节课：上机/笔试部分内容讲解', 'position': 0}).json()
    asset = client.post(f"/api/courses/lessons/{lesson['id']}/assets?kind=document", headers=admin,
                        files={'file': ('handout.md', '# 原有简短题单'.encode(), 'text/markdown')}).json()
    with connect() as db:
        original = dict(db.execute('SELECT * FROM course_assets WHERE id=?', (asset['id'],)).fetchone())
        items = [tuple(r) for r in db.execute('SELECT * FROM course_lesson_items WHERE lesson_id=?', (lesson['id'],))]
        algorithm_id = db.execute("SELECT value FROM app_settings WHERE key='course_seed:algorithm-beginner'").fetchone()[0]
    algorithm_id = json.loads(algorithm_id)['course_id']
    command = [sys.executable, 'scripts/import_rescue_catalog.py', '--course-id', str(course['id']),
               '--lesson-id', str(lesson['id']), '--asset-id', str(asset['id']), '--algorithm-course-id', str(algorithm_id)]
    def run(*extra):
        result = subprocess.run(command + list(extra), capture_output=True, text=True, env=os.environ.copy())
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    assert run()['apply'] is False
    with connect() as db:
        assert dict(db.execute('SELECT * FROM course_assets WHERE id=?', (asset['id'],)).fetchone()) == original
    assert run('--apply')['total'] == 232
    assert run('--apply')['created'] == []
    with connect() as db:
        updated = dict(db.execute('SELECT * FROM course_assets WHERE id=?', (asset['id'],)).fetchone())
        assert items == [tuple(r) for r in db.execute('SELECT * FROM course_lesson_items WHERE lesson_id=?', (lesson['id'],))]
    directory = Path(load_config()['course_media']['directory']) / 'assets'
    assert (directory / updated['storage_name']).read_text().count('[开始练习]') == 361
    assert (directory / original['storage_name']).exists()
    assert updated['id'] == original['id'] and updated['storage_name'] != original['storage_name']
