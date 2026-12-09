"""Editorial seed updates preserve administrator edits and solved progress."""
import hashlib
import json
import sqlite3
from pathlib import Path

from app.services.coding_schema import initialize_coding

ASSETS = Path(__file__).resolve().parents[1] / 'app/assets/coding'


def test_seed_revises_only_original_local_statements(tmp_path, monkeypatch):
    from app.services import coding_schema

    old = '## 题目描述\n矩阵鞍点。旧整理说明。'
    revised = '## 题目描述\n找出每行最大且所在列最小的所有元素。'
    question = dict(source_key='fixture-local', stage_id='fixture', title='鞍点',
                    difficulty=2, stars=4, statement=old, samples=[{'input': '1 1\n2', 'output': '1 1 2'}])
    catalog = dict(stages=[dict(id='fixture', title='题单', position=0)], questions=[question])
    (tmp_path / 'catalog.json').write_text(json.dumps(catalog))
    monkeypatch.setattr(coding_schema, 'ASSETS', tmp_path)
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    initialize_coding(db)
    before = dict(db.execute('SELECT * FROM coding_questions').fetchone())
    question['statement'] = revised
    (tmp_path / 'catalog.json').write_text(json.dumps(catalog))
    (tmp_path / 'local-statement-updates.json').write_text(json.dumps({
        'fixture-local': hashlib.sha256(old.encode()).hexdigest(),
    }))
    initialize_coding(db)
    after = dict(db.execute('SELECT * FROM coding_questions').fetchone())
    assert after['statement'] == revised
    assert after['id'] == before['id']
    assert after['content_version'] == before['content_version']
    assert after['version'] == before['version'] + 1
    for key in ('samples', 'reference_code', 'judge_mode', 'source_info'):
        assert after[key] == before[key]
    initialize_coding(db)
    assert dict(db.execute('SELECT * FROM coding_questions').fetchone()) == after

    # Even the old statement is ineligible once a question uses a remote judge.
    db.execute("UPDATE coding_questions SET statement=?,judge_mode='luogu'", (old,))
    initialize_coding(db)
    assert db.execute('SELECT statement FROM coding_questions').fetchone()[0] == old
    db.execute("UPDATE coding_questions SET statement='管理员补充的题面',judge_mode='samples'")
    initialize_coding(db)
    assert db.execute('SELECT statement FROM coding_questions').fetchone()[0] == '管理员补充的题面'
    db.close()


def test_local_template_statements_explain_the_problem_and_input_lines():
    catalog = json.loads((ASSETS / 'catalog.json').read_text())
    questions = [q for q in catalog['questions']
                 if q['judge_mode'] == 'samples' and q['source_key'].startswith('template-')]
    assert len(questions) == 51
    for question in questions:
        statement = question['statement']
        assert 'PDF 模板整理' not in statement, question['source_key']
        assert '不冒充来源平台' not in statement, question['source_key']
        description = statement.split('## 题目描述\n', 1)[1].split('\n\n## 输入格式', 1)[0]
        assert len(description) > len(question['title']) + 25, question['source_key']
        inputs = statement.split('## 输入格式\n', 1)[1].split('\n\n## 输出格式', 1)[0]
        assert '行' in inputs or '文件结束' in inputs, question['source_key']
