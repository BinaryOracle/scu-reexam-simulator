"""Original links cannot silently retain adapted statements or sample-only judging."""
import copy
import json
from pathlib import Path
import pytest
from app.services.coding_sources import linked_problem, source_target, restore_source
from test_system import client, login
from test_coding import _stage


@pytest.mark.parametrize(('url','target'), [
    ('https://leetcode.cn/problems/sudoku-solver/', ('leetcode','sudoku-solver')),
    ('https://leetcode.cn/problems/powx-n/solutions/81371/foo/', ('leetcode','powx-n')),
    ('https://leetcode.cn/problems/surrounded-regions/submissions/460070969/', ('leetcode','surrounded-regions')),
    ('http://luogu.com.cn/problem/p1784?x=1', ('luogu','P1784')),
    ('https://leetcode.cn.evil.test/problems/x/', None),
    ('https://leetcode.cn@evil.test/problems/x/', None),
    ('https://leetcode.cn:invalid/problems/x/', None),
    ('https://leetcode.cn/problems/', None),
    ('https://blog.example.com/article/1', None),
])
def test_supported_original_identity(url, target):
    assert linked_problem(url) == target


def original():
    return dict(title='解数独',statement='官方题面 `board`',samples=[{'input':'board = [["."]]','output':'[["1"]]'}],
                starter_codes={'cpp11':'class Solution {};'},source_url='https://leetcode.cn/problems/sudoku-solver/',
                remote_platform='leetcode',remote_problem_id='sudoku-solver',judge_mode='luogu',
                source_info={'platform':'leetcode','question_id':'37','leetcode_metadata':json.dumps({
                    'name':'solveSudoku','params':[{'name':'board','type':'character[][]'}],
                    'return':{'type':'void'}})})


def test_restoration_changes_the_whole_judging_format_without_losing_placement():
    item=dict(id=192,stage_id='search',title='解唯一解数独',statement='9 行数字',samples=[],
              reference_code='print(input())',source_key='template-16-75',position=12,stars=5,
              judge_mode='samples',source_info={'kind':'template_adapter','pages':[23],'pdf_reference_code':'incompatible'})
    before=copy.deepcopy(item)
    restored=restore_source(item,original())
    assert item == before
    assert restored['id']==192 and restored['stage_id']=='search' and restored['position']==12
    assert restored['statement']=='官方题面 `board`' and restored['samples']==original()['samples']
    assert restored['judge_mode']=='luogu' and restored['remote_platform']=='leetcode'
    assert restored['starter_codes']==original()['starter_codes']
    assert restored['reference_code']=='' and 'pdf_reference_code' not in restored['source_info']
    assert restored['source_info']['pages']==[23]
    assert restore_source(restored,original())==restored


def test_wrong_related_links_are_corrected_but_later_platform_edits_are_respected():
    assert source_target({'source_key':'template-84-79','judge_mode':'samples',
                          'source_url':'https://leetcode.cn/problems/number-of-islands/'})==('leetcode','surrounded-regions')
    assert source_target({'source_key':'template-84-79','judge_mode':'luogu',
                          'source_url':'https://leetcode.cn/problems/two-sum/'})==('leetcode','two-sum')


def test_saving_original_link_imports_statement_samples_templates_and_judging_together(client, monkeypatch):
    from app.services import coding_platforms
    admin=login(client,'manager');stage=_stage(client,admin)
    calls=[]
    monkeypatch.setattr(coding_platforms,'problem',lambda *args: calls.append(args) or original())
    response=client.post('/api/admin/coding/questions',headers=admin,json={
        'stage_id':stage['id'],'title':'适配题','statement':'旧的标准输入描述','judge_mode':'samples',
        'source_url':'https://leetcode.cn/problems/sudoku-solver/','samples':[]})
    assert response.status_code==201,response.text
    saved=response.json()
    for key in ['statement','samples','starter_codes','judge_mode','remote_platform','remote_problem_id']:
        assert saved[key]==original()[key]
    assert calls==[('leetcode','sudoku-solver')]
    response=client.post(f'/api/coding/questions/{saved["id"]}/submissions',headers=login(client,'alice'),json={
        'language':'cpp11','source':'class Solution {};'} )
    assert response.status_code==200,response.text
    assert response.json()['status']=='Waiting for browser extension'
    assert response.json()['remote_platform']=='leetcode'
    assert response.json()['remote_problem_id']=='sudoku-solver'


def test_failed_original_import_does_not_save_fabricated_sample_only_question(client, monkeypatch):
    from app.services import coding_platforms
    from app.services.leetcode_catalog import LeetCodeCatalogError
    from app.db import connect
    admin=login(client,'manager');stage=_stage(client,admin)
    def fail(*_): raise LeetCodeCatalogError('平台暂不可用')
    monkeypatch.setattr(coding_platforms,'problem',fail)
    with connect() as db: before=db.execute('select count(*) from coding_questions').fetchone()[0]
    response=client.post('/api/admin/coding/questions',headers=admin,json={
        'stage_id':stage['id'],'title':'待导入','statement':'旧题面','judge_mode':'samples',
        'source_url':'https://leetcode.cn/problems/sudoku-solver/','samples':[{'input':'1','output':'1'}]})
    assert response.status_code==422 and '尚未保存' in response.text
    with connect() as db: assert db.execute('select count(*) from coding_questions').fetchone()[0]==before


def test_mismatched_luogu_source_is_rejected_without_network(client):
    admin=login(client,'manager');stage=_stage(client,admin)
    response=client.post('/api/admin/coding/questions',headers=admin,json={
        'stage_id':stage['id'],'title':'错误关联','statement':'描述','judge_mode':'luogu',
        'remote_platform':'luogu','remote_problem_id':'P1001','source_url':'https://www.luogu.com.cn/problem/P1784'})
    assert response.status_code==422 and '不一致' in response.text


def test_legacy_luogu_seed_defaults_do_not_discard_existing_reference_programs():
    item=original();item.update(remote_platform='luogu',remote_problem_id='P1784',source_info={})
    seed={**item,'reference_code':'// existing reference'};seed.pop('remote_platform')
    assert restore_source(seed,item)['reference_code']=='// existing reference'
