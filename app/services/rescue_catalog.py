"""Import the exam rescue collection using shared canonical coding questions."""
import json
import re
import time
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[1] / 'assets/coding/rescue-list.json'
STAGE_ID = 'exam-rescue'
PRACTICE_DESCRIPTION = '用典型题目练习读题分析、算法选择与代码实现。'
INTRODUCTION = '''# 机试救命题单

从基础巩固到考前查缺补漏，按自己的基础和备考时间选择一条路线。题单共包含 **232 道不同题目**；同一道题可能在不同专题中再次出现，用于从另一种思路复习，不需要重复添加到个人题库。

## 机试考试技巧

1. **有节奏地跳题。** 不要一遇到困难就放弃。可以先给自己 5–10 分钟，如果仍完全没有思路，或反复调试无果，再转向下一题。跳过前保存已有代码，避免每道题都只完成一半。
2. **保持自己的节奏。** 不受他人的作答速度、讨论声或键盘声影响，按照预先安排的顺序和时间分配完成考试。
3. **提前熟悉环境。** 练习编译、运行、终端输入输出以及复制粘贴代码，避免在考场上因工具操作浪费时间。
4. **争取部分分。** 先观察数据范围与特殊情况。完整解法暂时写不出时，可以提交能正确处理部分范围的解法，例如适用范围内的 Floyd 或特殊情况判断。部分分取决于实际测试点，不能保证得分。
5. **检查实现细节。** 熟悉邻接表、链式前向星等图存储方式，复习常用模板中的数组容量、初始化和边界条件，避免有思路却写不出基础实现。
6. **进行计时练习。** 考前安排几次完整模拟，练习选题、调试和时间分配，并在结束后复盘。

## 如何使用题单

- **时间紧或基础薄弱：** 优先完成路线一，重点掌握递归、DFS/BFS、复杂模拟、最短路和最小生成树。基础熟练后，再进入路线二。
- **已有一定基础：** 使用路线二查缺补漏，按专题检查能否独立分析、实现并处理边界情况。
- **练习时：** 先独立思考，再检查错误，最后总结方法；重复出现的题目可以尝试对应专题的另一种解法。

> 这是一份备考练习清单，覆盖范围有限。题目和方法用于训练，不代表当年考试范围或命题保证。
'''


def load_manifest():
    """Return the committed, corrected problem links and ordered study tracks."""
    return json.loads(MANIFEST.read_text(encoding='utf-8'))


def problem_order(manifest):
    """Return one entry per platform problem, preserving its first appearance."""
    result = {}
    for track in manifest['tracks']:
        for group in track['groups']:
            for question in group['questions']:
                pid = question['id']
                if not re.fullmatch(r'[PB][0-9]+', pid):
                    raise ValueError(f'无效洛谷题号：{pid}')
                result.setdefault(pid, {**question, 'topic': group['title']})
    return list(result.values())


def render_markdown(manifest, question_ids=None):
    """Render every topic occurrence, optionally linking to this site's shared records."""
    lines = [INTRODUCTION.rstrip()]
    for index, track in enumerate(manifest['tracks']):
        lines += ['', '## 路线' + ('一：基础巩固' if index == 0 else '二：查缺补漏'), '',
                  '适合时间有限或基础薄弱的同学。先掌握基础题型，再练经典模板。' if index == 0
                  else '适合已经持续练习、有一定基础的同学。按专题检查薄弱环节，补齐关键方法。']
        for group in track['groups']:
            lines += ['', f"### {group['title']}", '', '| 题号 | 题目 |' + (' 站内练习 |' if question_ids is not None else ''),
                      '| --- | --- |' + (' --- |' if question_ids is not None else '')]
            for q in group['questions']:
                title = q['title'].replace('|', '\\|')
                row = f"| [{q['id']}](https://www.luogu.com.cn/problem/{q['id']}) | {title} |"
                if question_ids is not None:
                    row += f" [开始练习](/#view=coding/question/{question_ids[q['id']]}) |"
                lines.append(row)
    lines += ['', '## 练习与复盘', '',
              '在“算法带刷 → 机试救命题单”中可以集中查看本题单。相同题目共用收藏、提交与通过记录；在原有题单中完成的题目也会同步显示进度。', '',
              '题号校正：字符串的展开为 **P1098**，排座椅为 **P1056**，链接已按题名修正。', '',
              '[查看原在线题单](https://my.feishu.cn/docx/Yg0nd3iqzoi0r9xUvA4cbP5wnsc)', '']
    return '\n'.join(lines)


def plan_import(db, manifest):
    """Resolve public canonical records; reject ambiguity or missing cached content."""
    plan = []
    for question in problem_order(manifest):
        pid = question['id']
        rows = db.execute("""SELECT q.id,q.active,s.active AS stage_active FROM coding_questions q
            JOIN coding_stages s ON s.id=q.stage_id WHERE q.deleted=0 AND q.visibility='public'
            AND q.remote_platform='luogu' AND upper(q.remote_problem_id)=?""", (pid,)).fetchall()
        if len(rows) > 1:
            raise ValueError(f'{pid} 已存在多个公开记录，请先指定唯一引用，未执行导入')
        if rows and not (rows[0]['active'] and rows[0]['stage_active']):
            raise ValueError(f'{pid} 已停用，请先确认其状态，未执行导入')
        seed = manifest.get('seed_questions', {}).get(pid)
        if not rows and not (seed and seed.get('statement') and seed.get('samples')):
            raise ValueError(f'{pid} 不在题库中且缺少完整缓存题面，未执行导入')
        plan.append({**question, 'question_id': rows[0]['id'] if rows else None})
    return plan


def import_collection(db, manifest, *, course_title):
    """Write memberships and missing questions in the caller's transaction; repeated runs reuse IDs."""
    plan = plan_import(db, manifest)
    db.execute('''INSERT INTO coding_stages(id,title,description,position,active)
        SELECT ?,'机试救命题单','两条学习路线，覆盖基础巩固与考前查缺补漏；已有题目的练习进度自动同步。',
        COALESCE(MAX(position),-1)+1,1 FROM coding_stages WHERE true ON CONFLICT(id) DO NOTHING''', (STAGE_ID,))
    result, created = {}, []
    for position, item in enumerate(plan):
        pid, qid = item['id'], item['question_id']
        if qid is None:
            seed = manifest['seed_questions'][pid]
            qid = db.execute('''INSERT INTO coding_questions(source_key,stage_id,title,topic,difficulty,stars,
                position,statement,samples,source_url,remote_problem_id,remote_platform,judge_mode,
                source_info,visibility,review_status,created,updated)
                VALUES (?,?,?,?,1,3,?,?,?,?,?,'luogu','luogu',?,'public','approved',?,?)''',
                (f'exam-rescue:luogu:{pid}', STAGE_ID, seed['title'], item['topic'], position,
                 seed['statement'], json.dumps(seed['samples'], ensure_ascii=False),
                 f'https://www.luogu.com.cn/problem/{pid}', pid,
                 json.dumps({'platform': 'luogu', 'problem_id': pid}, ensure_ascii=False), time.time(), time.time())).lastrowid
            created.append(pid)
        db.execute('''INSERT INTO coding_stage_questions(stage_id,question_id,position) VALUES (?,?,?)
            ON CONFLICT(stage_id,question_id) DO UPDATE SET position=excluded.position''', (STAGE_ID, qid, position))
        result[pid] = qid
    db.execute('UPDATE coding_stages SET title=?,description=? WHERE id=?',
               (course_title, PRACTICE_DESCRIPTION, 'algorithm-book'))
    return {'question_ids': result, 'total': len(result), 'created': created, 'reused': len(result) - len(created)}
