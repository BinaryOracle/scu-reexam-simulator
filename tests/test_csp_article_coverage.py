"""The audited article's 135 identities must remain independently discoverable."""
import json
import re
from pathlib import Path

from app.services.problem_content import render_statement

ROOT = Path(__file__).resolve().parents[1]


def test_all_article_problems_have_complete_unique_catalog_entries():
    index = json.loads((ROOT / 'tests/fixtures/csp-article-index.json').read_text())
    catalog = json.loads((ROOT / 'app/assets/coding/catalog.json').read_text())
    collection = next(c for c in catalog['collections'] if c['id'] == 'csp-historic')
    questions = {q['source_key']: q for q in catalog['questions']}
    by_code = {item['display_title'].split()[0]: item for item in collection['items']}
    assert len(index['items']) == 135
    assert len(by_code) == len(collection['items'])
    missing = [r['code'] for r in index['items'] if r['code'] not in by_code]
    assert not missing, missing
    for expected in index['items']:
        item = by_code[expected['code']]
        normalize = lambda value: re.sub(r'[\s·（）()！!]', '', value).lower()
        assert normalize(expected['title']) in normalize(item['display_title'])
        question = questions[item['question_key']]
        statement = question['statement']
        assert re.search(r'输入(格式|描述)', statement), expected['code']
        assert re.search(r'输出(格式|描述)', statement), expected['code']
        assert all(s['input'].strip() and s['output'].strip() for s in question['samples'])
        assert question['samples'], expected['code']
        assert question['source_url'].startswith(('https://', 'http://118.190.20.162/'))
        html = render_statement(statement)
        assert 'data-w-e-type' not in html
        for path in re.findall(r'!\[[^\]]*\]\((/static/coding/csp/[^)]+)\)', statement):
            assert (ROOT / 'app' / path.lstrip('/')).is_file(), path
    # Identical names can describe different exams and must not collapse.
    assert by_code['201604-4']['question_key'] != by_code['201712-2']['question_key']


def test_imported_neural_network_equations_and_tables_survive_rendering():
    catalog = json.loads((ROOT / 'app/assets/coding/catalog.json').read_text())
    questions = {q['source_key']: q for q in catalog['questions']}
    statement = questions['csp-202109-3']['statement']
    assert r'v_k=v_{k-1}' in statement
    assert r'u_k=u_{k-1}' in statement
    assert '| 3 | ≤$10^{5}$ | ≤$10^{3}$ | ≤$10^{3}$ | ≤$10^{3}$ | ≤10 | 30 |' in statement
    assert '<table>' in render_statement(questions['csp-202112-3']['statement'])
    assert '| 27 | 小写 |  | 小写 |' in questions['csp-202112-3']['statement']
    art = render_statement(questions['csp-201909-3']['statement'])
    assert '<strong>前景色（字符的颜色）</strong>' in art
    assert '<strong>背景色（未被字符遮盖处的颜色）</strong>' in art
