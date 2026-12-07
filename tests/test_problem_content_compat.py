"""Imported and stored problem content renders and supplies public examples consistently."""
from app.services.leetcode_catalog import _markdown, examples
from app.services.problem_content import public_problem, render_statement
from test_system import client, login


def test_imported_chinese_bold_and_paragraph_examples():
    statement = _markdown(
        '<p>找出<strong>和为目标值 </strong><code>target</code>的整数。</p>'
        '<p><strong>示例 1：</strong></p>'
        '<p><strong>输入：</strong>nums = [2,7,11,15], target = 9<br>'
        '<strong>输出：</strong>[0,1]<br><strong>解释：</strong>正确</p>'
        '<p><strong>示例 2：</strong></p><pre><strong>输入：</strong>'
        'nums = [3,2,4], target = 6\n<strong>输出：</strong>[1,2]</pre>')
    assert examples(statement) == [
        {'input': 'nums = [2,7,11,15], target = 9', 'output': '[0,1]'},
        {'input': 'nums = [3,2,4], target = 6', 'output': '[1,2]'},
    ]
    html = render_statement(statement)
    assert '<strong>和为目标值</strong>' in html
    assert '<strong>输入：</strong>nums' in html
    assert '**' not in html


def test_legacy_content_repairs_only_inline_emphasis_and_keeps_code_math_and_safety():
    statement = ('** 带空格的加粗 **，**说明：**English，**含 `代码` 的内容 **。\n\n'
                 '`**literal**`\n\n```text\n**literal **\n```\n\n'
                 r'\*\*escaped\*\* $a**b$' '\n\n'
                 '**<script>alert(1)</script> ** [链接](javascript:alert(1))')
    html = render_statement(statement)
    assert '<strong>带空格的加粗</strong>' in html
    assert '<strong>说明：</strong>English' in html
    assert '<strong>含 <code>代码</code> 的内容</strong>' in html
    assert '<code>**literal**</code>' in html
    assert '**literal **\n</code>' in html
    assert '**escaped**' in html and 'a**b' in html
    assert '<script>' not in html and 'href="javascript:' not in html


def test_adjacent_strong_and_italic_from_cached_two_sum_statement():
    html = render_statement('找出 **和为目标值 ***`target`* 的两个整数。`-1`** **。')
    assert '<strong>和为目标值</strong><em><code>target</code></em>' in html
    assert '**' not in html


def test_empty_italic_inside_imported_bold_and_between_inline_code():
    statement = _markdown(
        '<p>该数组已按<strong><em> </em>非递减顺序排列</strong>。</p>'
        '<p>下标 <code>index1</code><em> </em>和<em> </em><code>index2</code>。</p>')
    html = render_statement(statement)
    assert '<strong> 非递减顺序排列</strong>' in html
    assert '<code>index1</code> 和 <code>index2</code>' in html
    assert '*' not in html


def test_empty_imported_emphasis_does_not_modify_literal_asterisks():
    html = render_statement('`* *`\n\n```text\n*** *literal**\n```\n\n'
                            r'\* \* $a * b$' '\n\n普通乘法 a * b，以及 *斜体* 和 ***粗斜体***。')
    assert '<code>* *</code>' in html
    assert '*** *literal**\n</code>' in html
    assert '* *' in html and 'a * b' in html
    assert '<em>斜体</em>' in html
    assert '<em><strong>粗斜体</strong></em>' in html


def test_existing_contest_problem_backfills_examples_without_modifying_storage():
    row = {'id': 7, 'title': '两数之和', 'statement':
           '**输入：**nums = [2,7], target = 9\n**输出：**[0,1]\n**解释：**两数相加。',
           'sample_input': '', 'sample_output': '', 'remote_problem_id': 'two-sum',
           'remote_platform': 'leetcode', 'samples': '[]'}
    result = public_problem(row)
    assert result['samples'] == [{'input': 'nums = [2,7], target = 9', 'output': '[0,1]'}]
    assert row['samples'] == '[]'


def test_english_examples_keep_multiline_output_and_empty_or_falsy_json_values():
    statement = ('**Example 1:**\n\n```text\nInput: n = 0\nOutput: false\n'
                 'Explanation: Nothing matches.\n```\n\n**Example 2:**\n\n'
                 'Input: nums = []\nOutput: []\nConstraints: n >= 0')
    assert examples(statement) == [{'input': 'n = 0', 'output': 'false'},
                                    {'input': 'nums = []', 'output': '[]'}]


def test_existing_practice_question_refills_examples_on_read_without_network(client, monkeypatch):
    from test_coding import _stage, _question
    from app.db import connect
    from app.services import leetcode_catalog
    admin, alice = login(client, 'manager'), login(client, 'alice')
    item = _question(client, admin, _stage(client, admin), official=True)
    statement = '**输入：**nums = [2,7], target = 9\n**输出：**[0,1]\n**解释：**相加。'
    with connect() as db:
        db.execute("UPDATE coding_questions SET statement=?, samples='[]', remote_platform='leetcode' WHERE id=?",
                   (statement, item['id']))
    monkeypatch.setattr(leetcode_catalog, 'problem', lambda *_: (_ for _ in ()).throw(AssertionError('unexpected network')))
    response = client.get(f"/api/coding/questions/{item['id']}", headers=alice)
    assert response.status_code == 200, response.text
    assert response.json()['samples'] == [{'input': 'nums = [2,7], target = 9', 'output': '[0,1]'}]
    assert '**' not in response.json()['statement_html']
    with connect() as db:
        assert db.execute('SELECT samples FROM coding_questions WHERE id=?', (item['id'],)).fetchone()['samples'] == '[]'
