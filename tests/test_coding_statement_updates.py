"""Editorial seed updates preserve administrator edits and solved progress."""
import hashlib
import json
import sqlite3
from pathlib import Path

from app.services.coding_schema import initialize_coding
from app.services.problem_content import render_statement

ASSETS = Path(__file__).resolve().parents[1] / 'app/assets/coding'


def test_csp_insertion_preserves_chronology_and_administrator_order(tmp_path, monkeypatch):
    from app.services import coding_schema

    monkeypatch.setattr(coding_schema, 'ASSETS', tmp_path)
    questions = [dict(source_key=key, stage_id='csp-historic', title=key)
                 for key in ('earlier', 'later')]
    collection = dict(id='csp-historic', title='CSP', description='',
                      question_keys=['earlier', 'later'])
    catalog = dict(stages=[dict(id='csp-historic', title='CSP', position=0)],
                   questions=questions, collections=[collection])
    path = tmp_path / 'catalog.json'
    path.write_text(json.dumps(catalog))
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    initialize_coding(db)
    questions.append(dict(source_key='ticket', stage_id='csp-historic', title='火车购票'))
    collection['question_keys'].insert(1, 'ticket')
    path.write_text(json.dumps(catalog))
    initialize_coding(db)
    query = '''SELECT q.source_key,m.position FROM coding_stage_questions m
        JOIN coding_questions q ON q.id=m.question_id WHERE m.stage_id='csp-historic'
        ORDER BY m.position,q.id'''
    assert [(row['source_key'], row['position']) for row in db.execute(query)] == [
        ('earlier', 0), ('ticket', 1), ('later', 2)]
    db.execute("UPDATE coding_stage_questions SET position=10 WHERE question_id=(SELECT id FROM coding_questions WHERE source_key='earlier')")
    initialize_coding(db)
    assert [(row['source_key'], row['position']) for row in db.execute(query)] == [
        ('ticket', 1), ('later', 2), ('earlier', 10)]
    collection['previous_positions'] = dict(earlier=0, later=0, ticket=1)
    path.write_text(json.dumps(catalog))
    db.execute("UPDATE coding_stage_questions SET position=0")
    db.execute("UPDATE coding_stage_questions SET position=1 WHERE question_id=(SELECT id FROM coding_questions WHERE source_key='ticket')")
    initialize_coding(db)
    assert [(row['source_key'], row['position']) for row in db.execute(query)] == [
        ('earlier', 0), ('ticket', 1), ('later', 2)]
    initialize_coding(db)
    assert [(row['source_key'], row['position']) for row in db.execute(query)] == [
        ('earlier', 0), ('ticket', 1), ('later', 2)]
    db.close()


def test_csp_html_notes_are_markdown_quotes_without_changing_code_examples():
    source = json.loads((ASSETS / 'csp-historic.json').read_text())
    catalog = json.loads((ASSETS / 'catalog.json').read_text())
    cached = {q['source_key']: q for q in catalog['questions']}
    note_keys = ['202403-2', '202406-3', '202603-2', '202603-5', '202605-5',
                 '201312-4', '201809-5', '201912-5', '202104-5',
                 '202206-1', '202206-2', '202206-3', '202206-4', '202206-5']
    for code in note_keys:
        question = next(q for q in source['questions'] if q['source_key'] == 'csp-' + code)
        assert question['statement'] == cached[question['source_key']]['statement']
        html = render_statement(question['statement'])
        assert '<blockquote>' in html, code
        assert '&lt;blockquote' not in html and '&lt;p&gt;' not in html, code
        if code.startswith('202206-'):
            assert '中国计算机学会（CCF）' in html
            assert 'href="https://www.ccf.org.cn/"' in html
        if code == '202605-5':
            assert '<s>' in html
    similarity = cached['csp-202403-2']['statement']
    assert '$n,m$' in similarity and 'Jaccard' in similarity
    # HTML in the selector exercise is input data, not a source-site note.
    selectors = cached['csp-201809-3']['statement']
    assert '<html>' in selectors
    assert '&lt;html&gt;' in render_statement(selectors)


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
