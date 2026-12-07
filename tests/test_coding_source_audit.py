"""Whole-catalog repairs remain atomic, repeatable and tied to the selected original."""
import copy
import json
import sqlite3
from pathlib import Path
import pytest
from scripts.audit_coding_sources import changes_for, plan, apply_database, decoded, refresh_cache
from app.services.coding_sources import source_target
from app.services.leetcode_examples import normalize_examples


def row():
    return dict(id=192,source_key='template-16-75',title='解唯一解数独',statement='旧标准输入题面',
                samples='[{"input":"1","output":"1"}]',starter_codes='{}',source_info='{"kind":"template_adapter"}',
                source_url='https://leetcode.cn/problems/sudoku-solver/',remote_platform='luogu',remote_problem_id='',
                judge_mode='samples',reference_code='print(input())',version=2,content_version=1,updated=1,deleted=0)


def cache():
    return json.loads(Path('app/assets/coding/official-cache.json').read_text())


def test_every_seed_with_an_original_uses_its_official_content_and_platform():
    c=cache();seed=json.loads(Path('app/assets/coding/catalog.json').read_text())
    for item in seed['questions']:
        target=source_target(item)
        if not target:continue
        official=c[':'.join(target)]
        assert item['judge_mode']=='luogu',item['source_key']
        for field in ['statement','samples','remote_platform','remote_problem_id','starter_codes']:
            assert item.get(field,{})==official.get(field,{}),(item['source_key'],field)
        assert item['source_url']==official['source_url']


def test_repair_preserves_id_and_does_not_grant_credit_for_old_adapted_submissions():
    db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
    before=row()
    db.execute('create table coding_questions('+','.join(key+' '+('INTEGER' if isinstance(value,int) else 'TEXT') for key,value in before.items())+')')
    db.execute('insert into coding_questions values ('+','.join('?' for _ in before)+')',tuple(before.values()))
    db.commit()
    changes,_=changes_for(before,cache())
    apply_database(db,[('coding_questions',before,changes)])
    after=dict(db.execute('select * from coding_questions').fetchone())
    assert after['id']==192 and after['version']==3 and after['content_version']==2
    assert after['judge_mode']=='luogu' and after['remote_problem_id']=='sudoku-solver'
    assert changes_for(after,cache())[0]=={}


def test_concurrent_change_aborts_entire_repair():
    db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
    before=row();second={**before,'id':193}
    db.execute('create table coding_questions('+','.join(key+' '+('INTEGER' if isinstance(value,int) else 'TEXT') for key,value in before.items())+')')
    for item in [before,second]:db.execute('insert into coding_questions values ('+','.join('?' for _ in before)+')',tuple(item.values()))
    db.execute('update coding_questions set title="管理员刚修改" where id=193');db.commit()
    changes,_=changes_for(before,cache())
    with pytest.raises(ValueError,match='已修改'):
        apply_database(db,[('coding_questions',before,changes),('coding_questions',second,changes)])
    assert db.execute('select judge_mode from coding_questions where id=192').fetchone()[0]=='samples'
    assert db.execute('select title from coding_questions where id=193').fetchone()[0]=='管理员刚修改'


def test_missing_original_is_an_error_instead_of_a_local_judge_fallback():
    report,mutations=plan({'coding_questions':[row()]},{})
    assert not mutations and report[0]['status']=='error'
    assert '缺少已抓取的官方内容' in report[0]['error']


def test_failed_refresh_blocks_repairs_even_when_an_older_original_is_cached(monkeypatch):
    from app.services import coding_platforms
    before = {'leetcode:sudoku-solver': cache()['leetcode:sudoku-solver']}
    saved = copy.deepcopy(before)
    def unavailable(*args):
        raise coding_platforms.CATALOG_ERRORS[0]('原题暂时不可用')
    monkeypatch.setattr(coding_platforms, 'problem', unavailable)
    refreshed = refresh_cache({'coding_questions': [row()]}, before)
    report, mutations = plan({'coding_questions': [row()]}, refreshed)
    assert before == saved
    assert not mutations and report[0]['status'] == 'error'


def test_refresh_removes_an_old_error_after_successful_fetch(monkeypatch):
    from app.services import coding_platforms
    official = cache()['leetcode:sudoku-solver']
    monkeypatch.setattr(coding_platforms, 'problem', lambda *args: {**official, 'statement_html': '<p>临时渲染</p>'})
    result = refresh_cache({'coding_questions': [row()]}, {'leetcode:sudoku-solver': {'error': '旧失败'}})
    item = result['leetcode:sudoku-solver']
    assert 'error' not in item and 'statement_html' not in item
    assert item['fetched_at'] and changes_for(row(), result)[0]['remote_platform'] == 'leetcode'


def test_imported_non_json_typography_keeps_string_contents_and_normalizes_arrays():
    metadata=json.dumps({'name':'f','params':[{'name':'board','type':'character[][]'},{'name':'text','type':'string'}],
                         'return':{'type':'character[][]'}})
    examples=[{'input':"board = [['X','O']]，text = \"a，b\"",'output':"[['O','O']]"}]
    normalized=normalize_examples(examples,metadata)
    assert normalized==[{'input':'[["X", "O"]]\n"a，b"','output':'[["O", "O"]]'}]
    assert examples[0]['output']=="[['O','O']]"


def test_all_public_official_samples_are_available_and_usable_or_explicitly_specialized():
    from app.services.coding_test_adapters import validate_cases, UnsupportedCase
    for key,item in cache().items():
        assert item['statement'].strip() and item['samples'],key
        if item['remote_platform']=='leetcode':
            try:validate_cases(item['samples'],item['source_info']['leetcode_metadata'])
            except UnsupportedCase:pass
