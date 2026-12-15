"""Coding practice ownership, moderation, fixed daily assignments and reward atomicity."""
from test_system import client, login


def test_home_requires_auth_and_does_not_assign_daily_question(client):
    alice = login(client, 'alice')
    assert client.get('/api/coding/home').status_code == 401
    response = client.get('/api/coding/home', headers=alice)
    assert response.status_code == 200, response.text
    assert response.json()['daily']['question_id'] is None
    assert response.json()['daily']['checked_in'] is False


def test_csp_historic_collection_seeds_distinct_questions_and_membership_titles(client):
    alice = login(client, 'alice')
    home = client.get('/api/coding/home', headers=alice)
    assert home.status_code == 200, home.text
    stage = next(item for item in home.json()['stages'] if item['id'] == 'csp-historic')
    assert stage['total'] == 193
    result = client.get('/api/coding/questions?stage_id=csp-historic&page_size=100', headers=alice)
    assert result.status_code == 200, result.text
    items = result.json()['items']
    assert result.json()['total'] == 193
    assert len(items) == 100
    assert len({item['id'] for item in items}) == 100
    assert all(item['display_title'].startswith('20') for item in items)
    assert all(item['samples'] for item in items)
    assert items[0]['display_title'].startswith('201312-1')
    second_page = client.get('/api/coding/questions?stage_id=csp-historic&page=2&page_size=100', headers=alice)
    assert len(second_page.json()['items']) == 93
    assert second_page.json()['items'][-1]['display_title'].startswith('202605-5')
    assert items[0]['display_title'] == '201312-1 出现次数最多的数'
    from app.db import connect, initialize
    with connect() as db:
        db.execute("UPDATE coding_questions SET title=title || ' - 题目列表' WHERE source_key='csp-202305-1'")
        db.execute("UPDATE coding_stage_questions SET display_title=display_title || ' - 题目列表' WHERE stage_id='csp-historic'")
    initialize()
    with connect() as db:
        question = db.execute("SELECT title FROM coding_questions WHERE source_key='csp-202305-1'").fetchone()
        label = db.execute("SELECT display_title FROM coding_stage_questions WHERE stage_id='csp-historic' AND question_id=(SELECT id FROM coding_questions WHERE source_key='csp-202305-1')").fetchone()
        assert question['title'] == 'CSP 202305-1 · 重复局面'
        assert label['display_title'] == '202305-1 重复局面'


def test_csp_train_ticket_is_in_collection_once_with_public_sample(client):
    from app.db import connect, initialize

    alice = login(client, 'alice')
    initialize()
    response = client.get('/api/coding/questions?stage_id=csp-historic&q=火车购票', headers=alice)
    assert response.status_code == 200, response.text
    assert response.json()['total'] == 1
    question = response.json()['items'][0]
    assert question['display_title'] == '201609-2 火车购票'
    assert question['samples'] == [{'input': '4\n2 5 4 2\n',
                                    'output': '1 2\n6 7 8 9 10\n11 12 13 14\n3 4\n'}]
    assert question['judge_mode'] == 'samples'
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM coding_questions WHERE source_key='csp-201609-2'").fetchone()[0] == 1


def _stage(client, admin, title='练习阶段', position=0):
    result = client.post('/api/admin/coding/stages', headers=admin,
                         json={'title': title, 'description': '按主题学习', 'position': position})
    assert result.status_code == 201, result.text
    return result.json()


def _question(client, actor, stage, *, official=False, **fields):
    result = client.post('/api/' + ('admin/' if official else '') + 'coding/questions', headers=actor, json={
        'stage_id': stage['id'], 'title': '整数求和', 'statement': '输出两个整数的和。',
        'samples': [{'input': '1 2', 'output': '3'}], 'reference_code': 'print(sum(map(int,input().split())))',
        'reference_language': 'python3', 'judge_mode': 'samples', **fields})
    assert result.status_code == 201, result.text
    return result.json()


def _approve(client, owner, admin, question):
    pending = client.post(f"/api/coding/questions/{question['id']}/submit", headers=owner,
                          json={'version': question['version']})
    assert pending.status_code == 200, pending.text
    result = client.post(f"/api/admin/coding/questions/{question['id']}/review", headers=admin,
                         json={'version': pending.json()['version'], 'approve': True})
    assert result.status_code == 200, result.text
    return result.json()


def test_adjacent_question_navigation_respects_order_filters_and_edges(client):
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    first = _question(client, admin, stage, official=True, title='第一题', topic='数组', position=0)
    second = _question(client, admin, stage, official=True, title='第二题', topic='数组', position=1)
    _question(client, admin, stage, official=True, title='其他主题', topic='字符串', position=2)
    base = f"/api/coding/questions/{first['id']}/next?stage_id={stage['id']}&topic=数组"
    assert client.get(base + '&direction=next', headers=alice).json()['question_id'] == second['id']
    assert client.get(f"/api/coding/questions/{second['id']}/next?stage_id={stage['id']}&topic=数组&direction=previous",
                      headers=alice).json()['question_id'] == first['id']
    assert client.get(f"/api/coding/questions/{first['id']}/next?stage_id={stage['id']}&topic=数组&direction=previous",
                      headers=alice).json()['question_id'] is None


def _judge(monkeypatch):
    from app.services import coding_judge
    monkeypatch.setattr(coding_judge, 'availability', lambda: {'available': True, 'languages': ['cpp11', 'c', 'python3'], 'notice': '公开样例评测'})
    monkeypatch.setattr(coding_judge, 'evaluate', lambda language, source, samples: {
        'status': 'Accepted', 'detail': '全部公开样例通过', 'passed_cases': len(samples), 'total_cases': len(samples)})


def test_reference_code_is_exposed_as_safe_markdown_html(client):
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, admin, stage, official=True,
                     reference_code='# 参考实现\n\n```cpp\nint main() {}\n```\n\n$x^2$')
    assert '<h1>参考实现</h1>' in item['reference_code_html']
    assert '<code class="language-cpp">int main() {}' in item['reference_code_html']
    assert '<script>' not in item['reference_code_html']
    detail = client.get(f"/api/coding/questions/{item['id']}", headers=alice)
    assert detail.status_code == 200, detail.text
    assert detail.json()['reference_code_html'] == item['reference_code_html']


def _solve(client, actor, qid):
    result = client.post(f'/api/coding/questions/{qid}/submissions', headers=actor,
                         json={'language': 'python3', 'source': 'print(sum(map(int,input().split())))'})
    assert result.status_code == 200, result.text
    assert result.json()['status'] == 'Accepted'
    return result.json()


def test_custom_test_cases_run_locally_without_creating_submission(client, monkeypatch):
    from app.services import coding_judge
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, admin, stage, official=True)
    _judge(monkeypatch)
    observed = []
    monkeypatch.setattr(coding_judge, 'evaluate', lambda language, source, samples: (
        observed.extend(samples) or {'status': 'Accepted', 'detail': '通过 2 / 2', 'passed_cases': 2, 'total_cases': 2}))
    response = client.post(f"/api/coding/questions/{item['id']}/run", headers=alice, json={
        'language': 'cpp11', 'source': 'int main() {}', 'cases': [
            {'input': '2 3', 'output': '5'}, {'input': '10 20', 'output': '30'}]})
    assert response.status_code == 200, response.text
    assert response.json()['total_cases'] == 2
    assert observed == [{'input': '2 3', 'output': '5'}, {'input': '10 20', 'output': '30'}]
    assert client.get(f"/api/coding/questions/{item['id']}/submissions", headers=alice).json()['items'] == []


def test_local_run_requires_at_least_one_test_case(client):
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, admin, stage, official=True)
    response = client.post(f"/api/coding/questions/{item['id']}/run", headers=alice, json={
        'language': 'python3', 'source': 'print(1)', 'cases': []})
    assert response.status_code == 422


def test_question_comments_support_nested_replies_likes_sorting_and_admin_pin(client):
    alice, bob, admin = login(client, 'alice'), login(client, 'bob'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, admin, stage, official=True)
    root = client.post(f"/api/coding/questions/{item['id']}/comments", headers=alice,
                       json={'body': '根评论内容'})
    assert root.status_code == 201, root.text
    reply = client.post(f"/api/coding/questions/{item['id']}/comments", headers=bob,
                        json={'body': '回复内容', 'parent_id': root.json()['id']})
    assert reply.status_code == 201, reply.text
    assert client.put(f"/api/coding/comments/{root.json()['id']}/like", headers=bob).json()['liked'] is True
    listing = client.get(f"/api/coding/questions/{item['id']}/comments?sort=hot", headers=alice).json()
    assert listing['items'][0]['id'] == root.json()['id']
    assert listing['items'][0]['like_count'] == 1
    assert listing['items'][1]['parent_id'] == root.json()['id']
    assert client.post(f"/api/coding/comments/{reply.json()['id']}/pin", headers=alice).status_code == 403
    assert client.post(f"/api/coding/comments/{reply.json()['id']}/pin", headers=admin).json()['pinned'] is True
    newest = client.get(f"/api/coding/questions/{item['id']}/comments?sort=new", headers=alice).json()
    assert newest['items'][0]['id'] == reply.json()['id']
    assert client.delete(f"/api/coding/comments/{root.json()['id']}/like", headers=bob).json()['liked'] is False


def test_private_visibility_admin_hierarchy_and_versioned_review(client):
    from test_admin_permissions import login as root_login
    alice, bob, admin = (login(client, name) for name in ('alice', 'bob', 'manager'))
    root = root_login(client, 'root', 'root')
    stage = _stage(client, admin)
    item = _question(client, alice, stage)
    assert client.get(f"/api/coding/questions/{item['id']}", headers=bob).status_code == 404
    assert client.get('/api/coding/questions?mine=true', headers=bob).json()['total'] == 0
    assert client.get('/api/admin/coding/questions?q=整数求和', headers=admin).json()['total'] == 0
    assert client.patch(f"/api/coding/questions/{item['id']}", headers=bob,
                        json={'version': 1, 'stars': 5}).status_code == 404
    pending = client.post(f"/api/coding/questions/{item['id']}/submit", headers=alice, json={'version': 1}).json()
    assert client.post(f"/api/admin/coding/questions/{item['id']}/review", headers=admin,
                       json={'version': 1, 'approve': True}).status_code == 409
    rejected = client.post(f"/api/admin/coding/questions/{item['id']}/review", headers=admin,
                           json={'version': pending['version'], 'approve': False, 'reason': '补充范围说明'}).json()
    assert rejected['review_status'] == 'rejected' and rejected['review_reason'] == '补充范围说明'
    approved = _approve(client, alice, admin, rejected)
    assert client.get(f"/api/coding/questions/{item['id']}", headers=bob).status_code == 200
    edited = client.patch(f"/api/coding/questions/{item['id']}", headers=alice,
                          json={'version': approved['version'], 'statement': '新题面'}).json()
    assert edited['visibility'] == 'private' and edited['review_status'] == 'draft'
    assert client.get(f"/api/coding/questions/{item['id']}", headers=bob).status_code == 404
    admin_item = _question(client, admin, stage, title='管理账号投稿')
    pending = client.post(f"/api/coding/questions/{admin_item['id']}/submit", headers=admin, json={'version': 1}).json()
    assert client.get('/api/admin/coding/questions?status=pending', headers=admin).json()['total'] == 0
    assert client.post(f"/api/admin/coding/questions/{admin_item['id']}/review", headers=admin,
                       json={'version': pending['version'], 'approve': True}).status_code == 404
    assert client.post(f"/api/admin/coding/questions/{admin_item['id']}/review", headers=root,
                       json={'version': pending['version'], 'approve': True}).status_code == 200
    assert client.get('/api/coding/home', headers=admin).json()['contribution']['credits_earned'] == 0


def test_stage_order_stars_pagination_disable_and_delete_protection(client):
    alice, admin = login(client, 'alice'), login(client, 'manager')
    first, second = _stage(client, admin, '先学', 200), _stage(client, admin, '后学', 201)
    one = _question(client, admin, first, official=True, position=5, title='专项排序一')
    two = _question(client, admin, first, official=True, position=2, title='专项排序二')
    assert client.post('/api/admin/coding/stages', headers=alice, json={'title': '盗建'}).status_code == 403
    result = client.get(f"/api/coding/questions?stage_id={first['id']}&page_size=1", headers=alice).json()
    assert result['items'][0]['id'] == two['id'] and result['pages'] == 2
    edited = client.patch(f"/api/admin/coding/questions/{one['id']}", headers=admin,
                          json={'version': 1, 'position': 1, 'stars': 5}).json()
    result = client.get(f"/api/coding/questions?stage_id={first['id']}", headers=alice).json()
    assert result['items'][0]['id'] == one['id'] and result['items'][0]['stars'] == 5
    assert client.delete(f"/api/admin/coding/stages/{first['id']}", headers=admin).status_code == 409
    assert client.patch(f"/api/admin/coding/stages/{second['id']}", headers=admin,
                        json={'position': 199}).status_code == 200
    stages = client.get('/api/coding/home', headers=alice).json()['stages']
    assert [s['id'] for s in stages].index(second['id']) < [s['id'] for s in stages].index(first['id'])
    assert client.patch(f"/api/admin/coding/questions/{one['id']}", headers=admin,
                        json={'version': edited['version'], 'active': False}).status_code == 200
    assert client.get(f"/api/coding/questions/{one['id']}", headers=alice).status_code == 404
    assert client.patch(f"/api/admin/coding/stages/{first['id']}", headers=admin, json={'active': False}).status_code == 200
    assert client.get(f"/api/coding/questions?stage_id={first['id']}", headers=alice).json()['total'] == 0
    assert client.delete(f"/api/admin/coding/stages/{second['id']}", headers=admin).status_code == 204


def test_question_list_filters_and_sorts_before_server_pagination(client):
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin, '分页筛选阶段')
    for index in range(25):
        _question(client, admin, stage, official=True, title=f'分页题目{index:02}',
                  topic='图论' if index % 2 else '搜索', stars=5 if index in (3, 18, 23) else 2,
                  position=index)
    response = client.get(f'/api/coding/questions?stage_id={stage["id"]}&stars=5&order=stars&page_size=2&page=2',
                          headers=alice)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['total'] == 3 and result['pages'] == 2
    assert len(result['items']) == 1 and result['items'][0]['stars'] == 5
    assert result['topics'] == ['图论', '搜索']
    assert result['items'][0]['title'] == '分页题目23'
    topic_page = client.get(f'/api/coding/questions?stage_id={stage["id"]}&topic=图论&page_size=2',
                            headers=alice).json()
    assert topic_page['total'] == 12 and all(item['topic'] == '图论' for item in topic_page['items'])
    difficulty_page = client.get(f'/api/coding/questions?stage_id={stage["id"]}&order=difficulty&page_size=2',
                                 headers=alice).json()
    assert [item['difficulty'] for item in difficulty_page['items']] == sorted(
        item['difficulty'] for item in difficulty_page['items'])


def test_position_zero_inserts_before_existing_questions_in_the_stage(client):
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    existing = _question(client, admin, stage, official=True, position=0, title='原有第一题')
    inserted = _question(client, admin, stage, official=True, position=0, title='插入第一题')
    result = client.get(f"/api/coding/questions?stage_id={stage['id']}", headers=alice)
    assert [item['id'] for item in result.json()['items'][:2]] == [inserted['id'], existing['id']]
    assert result.json()['items'][1]['position'] == 1


def test_solved_failed_and_favorite_views_are_user_scoped_and_persist(client, monkeypatch):
    from app.services import coding_judge
    alice, bob, admin = (login(client, name) for name in ('alice', 'bob', 'manager'))
    stage = _stage(client, admin)
    solved = _question(client, admin, stage, official=True, title='已完成题目')
    failed = _question(client, admin, stage, official=True, title='尝试未通过题目')
    _judge(monkeypatch)
    monkeypatch.setattr(coding_judge, 'evaluate', lambda language, source, samples: {
        'status': 'Accepted' if 'accepted' in source else 'Wrong Answer',
        'detail': '评测完成', 'passed_cases': 1 if 'accepted' in source else 0, 'total_cases': 1})
    for qid, code in ((solved['id'], 'accepted'), (failed['id'], 'failed')):
        response = client.post(f'/api/coding/questions/{qid}/submissions', headers=alice,
                               json={'language': 'cpp11', 'source': f'// {code}'})
        assert response.status_code == 200, response.text

    assert [item['id'] for item in client.get('/api/coding/questions?view=solved', headers=alice).json()['items']] == [solved['id']]
    assert [item['id'] for item in client.get('/api/coding/questions?view=failed', headers=alice).json()['items']] == [failed['id']]
    assert client.get('/api/coding/questions?view=failed', headers=bob).json()['items'] == []

    favorite = client.put(f"/api/coding/questions/{failed['id']}/favorite", headers=alice)
    assert favorite.status_code == 200 and favorite.json()['favorited'] is True
    assert client.get('/api/coding/questions?view=favorites', headers=alice).json()['items'][0]['id'] == failed['id']
    assert client.get('/api/coding/questions?view=favorites', headers=bob).json()['items'] == []
    assert client.get(f"/api/coding/questions/{failed['id']}", headers=alice).json()['favorited'] is True
    assert client.delete(f"/api/coding/questions/{failed['id']}/favorite", headers=alice).json()['favorited'] is False
    assert client.get('/api/coding/questions?view=favorites', headers=alice).json()['items'] == []


def test_daily_assignment_is_concurrent_fixed_private_and_requires_todays_pass(client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app.db import connect
    from app.services import coding_practice
    from datetime import date, timedelta
    _judge(monkeypatch)
    day = date(2026, 11, 15)
    monkeypatch.setattr(coding_practice, 'today', lambda: day)
    alice, bob, admin = (login(client, name) for name in ('alice', 'bob', 'manager'))
    stage = _stage(client, admin)
    own = _question(client, alice, stage)
    _question(client, bob, stage, title='他人私人题目')
    with connect() as db:
        db.execute("UPDATE coding_questions SET active=0 WHERE visibility='public'")
    _solve(client, alice, own['id'])
    day += timedelta(days=1)
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: client.post('/api/coding/daily', headers=alice), range(4)))
    assert all(result.status_code == 200 and result.json()['question_id'] == own['id'] for result in responses)
    assert client.post('/api/coding/checkin', headers=alice).status_code == 409
    _solve(client, alice, own['id'])
    assert client.post('/api/coding/checkin', headers=alice).json()['streak'] == 1
    assert client.get('/api/coding/home', headers=bob).json()['daily']['question_id'] is None
    with connect() as db:
        assert db.execute('SELECT COUNT(*) FROM coding_daily').fetchone()[0] == 1


def test_seven_fourteen_day_rewards_concurrent_checkin_and_broken_streak(client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app.db import connect
    from app.services import coding_practice
    from datetime import date, timedelta
    _judge(monkeypatch)
    day = date(2026, 11, 1)
    monkeypatch.setattr(coding_practice, 'today', lambda: day)
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, alice, stage)
    with connect() as db:
        db.execute("UPDATE coding_questions SET active=0 WHERE visibility='public'")
    for streak in range(1, 15):
        assert client.post('/api/coding/daily', headers=alice).json()['question_id'] == item['id']
        _solve(client, alice, item['id'])
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: client.post('/api/coding/checkin', headers=alice), range(3)))
        assert all(result.status_code == 200 for result in results)
        assert sum(not result.json()['already_checked'] for result in results) == 1
        assert all(result.json()['streak'] == streak for result in results)
        assert results[0].json()['credits'] == (streak // 7 if streak % 7 == 0 else 0)
        day += timedelta(days=1)
    assert client.get('/api/profile', headers=alice).json()['points'] == 3
    with connect() as db:
        assert db.execute("SELECT COUNT(*),SUM(delta) FROM points_ledger WHERE kind='coding_checkin'").fetchone()[:] == (2, 3)
    day += timedelta(days=1)
    client.post('/api/coding/daily', headers=alice)
    _solve(client, alice, item['id'])
    assert client.post('/api/coding/checkin', headers=alice).json()['streak'] == 1


def test_contribution_first_five_reward_and_policy_version_isolation(client):
    from app.db import connect
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    approved = []
    for index in range(5):
        approved.append(_approve(client, alice, admin, _question(client, alice, stage, title=f'投稿 {index}')))
    home = client.get('/api/coding/home', headers=alice).json()
    assert home['contribution']['approved_count'] == 5 and home['contribution']['credits_earned'] == 1
    settings = client.put('/api/admin/coding/settings', headers=admin, json={'questions_per_reward': 2, 'credits_per_reward': 3}).json()
    assert client.put('/api/admin/coding/settings', headers=admin,
                      json={'questions_per_reward': 2, 'credits_per_reward': 3}).json()['id'] == settings['id']
    edit = client.patch(f"/api/coding/questions/{approved[0]['id']}", headers=alice,
                        json={'version': approved[0]['version'], 'statement': '改进说明'}).json()
    _approve(client, alice, admin, edit)
    assert client.get('/api/coding/home', headers=alice).json()['contribution']['approved_count'] == 0
    for index in range(2):
        _approve(client, alice, admin, _question(client, alice, stage, title=f'新规则 {index}'))
    progress = client.get('/api/coding/home', headers=alice).json()['contribution']
    assert progress['approved_count'] == 2 and progress['credits_earned'] == 4
    with connect() as db:
        assert db.execute("SELECT COUNT(*),SUM(delta) FROM points_ledger WHERE kind='coding_contribution'").fetchone()[:] == (2, 4)
        assert db.execute('SELECT COUNT(*) FROM coding_contribution_approvals').fetchone()[0] == 7


def test_concurrent_review_grants_one_approval(client):
    from concurrent.futures import ThreadPoolExecutor
    from app.db import connect
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    client.put('/api/admin/coding/settings', headers=admin, json={'questions_per_reward': 1, 'credits_per_reward': 2})
    question = _question(client, alice, stage)
    pending = client.post(f"/api/coding/questions/{question['id']}/submit", headers=alice, json={'version': 1}).json()
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(lambda _: client.post(f"/api/admin/coding/questions/{question['id']}/review", headers=admin,
                                                       json={'version': pending['version'], 'approve': True}), range(3)))
    assert sorted(response.status_code for response in responses) == [200, 409, 409]
    with connect() as db:
        assert db.execute("SELECT COUNT(*),SUM(delta) FROM points_ledger WHERE kind='coding_contribution'").fetchone()[:] == (1, 2)


def test_local_judge_unavailable_and_private_history_survives_tombstone(client, monkeypatch):
    from app.services import coding_judge
    alice, bob, admin = (login(client, name) for name in ('alice', 'bob', 'manager'))
    stage = _stage(client, admin)
    item = _question(client, alice, stage, statement='<script>alert(1)</script>')
    assert '<script>' not in item['statement_html']
    monkeypatch.setattr(coding_judge, 'availability', lambda: {'available': False, 'languages': [], 'notice': '容器不可用'})
    failed = client.post(f"/api/coding/questions/{item['id']}/submissions", headers=alice,
                         json={'language': 'python3', 'source': 'print(3)'})
    assert failed.status_code == 503 and failed.json()['detail'] == '容器不可用'
    _judge(monkeypatch)
    result = _solve(client, alice, item['id'])
    assert client.get(f"/api/coding/submissions/{result['id']}", headers=bob).status_code == 404
    assert client.get(f"/api/coding/submissions/{result['id']}", headers=admin).status_code == 200
    assert client.delete(f"/api/coding/questions/{item['id']}", headers=alice).status_code == 204
    assert client.get(f"/api/coding/questions/{item['id']}", headers=alice).status_code == 404
    assert client.get(f"/api/coding/questions/{item['id']}/submissions", headers=alice).json()['items'][0]['source'] == result['source']
    assert client.delete(f"/api/admin/coding/stages/{stage['id']}", headers=admin).status_code == 409


def test_remote_result_owner_problem_id_terminal_and_replay_guards(client):
    alice, bob, admin = (login(client, name) for name in ('alice', 'bob', 'manager'))
    stage = _stage(client, admin)
    item = _question(client, admin, stage, official=True, judge_mode='luogu', remote_problem_id='P1001')
    def start():
        return client.post(f"/api/coding/questions/{item['id']}/submissions", headers=alice,
                           json={'source': 'int main() {}', 'language': 'cpp11'}).json()
    first, second = start(), start()
    assert first['remote_problem_id'] == 'P1001' and first['status'] == 'Waiting for browser extension'
    path = f"/api/coding/submissions/{first['id']}/remote-result"
    payload = {'remote_submission_id': '998877', 'remote_problem_id': 'P1001', 'status': 'Judging'}
    assert client.post(path, headers=bob, json=payload).status_code == 404
    assert client.post(path, headers=admin, json=payload).status_code == 404
    assert client.post(path, headers=alice, json=payload | {'remote_problem_id': 'P1000'}).status_code == 409
    assert client.post(path, headers=alice, json=payload | {'remote_submission_id': ''}).status_code == 422
    assert client.post(path, headers=alice, json=payload).status_code == 200
    assert client.post(path, headers=alice, json=payload | {'status': 'Submitted'}).status_code == 409
    assert client.post(path, headers=alice, json=payload | {'status': 'Accepted'}).status_code == 200
    assert client.post(path, headers=alice, json=payload | {'status': 'Accepted'}).status_code == 200
    assert client.post(path, headers=alice, json=payload | {'status': 'Wrong Answer'}).status_code == 409
    assert client.post(path, headers=alice, json=payload | {'remote_submission_id': '998878', 'status': 'Accepted'}).status_code == 409
    assert client.post(f"/api/coding/submissions/{second['id']}/remote-result", headers=alice,
                       json=payload | {'status': 'Accepted'}).status_code == 409


def test_leetcode_questions_submit_through_the_bridge_and_store_platform_results(client):
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, admin, stage, official=True, judge_mode='luogu', remote_platform='leetcode', remote_problem_id='two-sum',
                     source_url='https://leetcode.cn/problems/two-sum/', samples=[],
                     source_info={'platform': 'leetcode', 'question_id': '1'},
                     reference_code='class Solution { /* book solution */ };')
    assert item['judge_mode'] == 'luogu'
    assert item['remote_platform'] == 'leetcode'
    assert item['remote_problem_id'] == 'two-sum'

    submission = client.post(f"/api/coding/questions/{item['id']}/submissions", headers=alice,
                             json={'language': 'cpp11', 'source': 'class Solution {};'}).json()
    assert submission['status'] == 'Waiting for browser extension'
    result_path = f"/api/coding/submissions/{submission['id']}/remote-result"
    result = {'remote_submission_id': '123456789', 'remote_problem_id': 'two-sum',
              'platform': 'leetcode', 'status': 'Judging', 'detail': '评测中'}
    assert client.post(result_path, headers=alice, json=result).status_code == 200
    accepted = client.post(result_path, headers=alice, json=result | {'status': 'Accepted', 'detail': '通过 74 / 74'} )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()['status'] == 'Accepted'
    assert accepted.json()['remote_platform'] == 'leetcode'


def test_leetcode_bridge_rejects_a_mismatched_problem_slug(client):
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, admin, stage, official=True, judge_mode='luogu', remote_platform='leetcode', remote_problem_id='two-sum',
                     source_url='https://leetcode.cn/problems/two-sum/', samples=[],
                     source_info={'platform': 'leetcode', 'question_id': '1'})
    submission = client.post(f"/api/coding/questions/{item['id']}/submissions", headers=alice,
                             json={'language': 'cpp11', 'source': 'class Solution {};'}).json()
    result = {'remote_submission_id': '123456790', 'remote_problem_id': 'three-sum',
              'platform': 'leetcode', 'status': 'Accepted'}
    assert client.post(f"/api/coding/submissions/{submission['id']}/remote-result", headers=alice,
                       json=result).status_code == 409


def test_admin_can_import_leetcode_problem_with_official_templates(client, monkeypatch):
    import app.routes.coding as coding

    admin = login(client, 'manager')
    expected = {
        'title': '两数之和', 'statement': '给定数组。', 'samples': [], 'difficulty': 1,
        'remote_problem_id': 'two-sum', 'remote_platform': 'leetcode', 'judge_mode': 'luogu',
        'source_url': 'https://leetcode.cn/problems/two-sum/',
        'starter_codes': {'cpp11': 'class Solution {};'},
        'source_info': {'platform': 'leetcode', 'question_id': '1', 'sample_test_case': '2'},
    }
    monkeypatch.setattr(coding.leetcode_catalog, 'problem', lambda slug: expected | {'remote_problem_id': slug})
    response = client.post('/api/admin/coding/import-leetcode', headers=admin, json={'slug': 'two-sum'})
    assert response.status_code == 200, response.text
    assert response.json()['source_info']['question_id'] == '1'
    assert client.post('/api/coding/import/leetcode', headers=admin, json={'slug': 'two-sum'}).status_code == 200


def test_contest_and_personal_question_search_dispatch_to_leetcode_cn_adapter(client, monkeypatch):
    from app.services import leetcode_catalog

    admin, alice = login(client, 'manager'), login(client, 'alice')
    observed = []
    monkeypatch.setattr(leetcode_catalog, 'search', lambda query: (
        observed.append(query) or [{'problem_id': 'two-sum', 'number': '1', 'title': '两数之和'}]
    ))

    contest = client.get('/api/admin/platforms/leetcode/problem-suggestions?q=两数之和', headers=admin)
    personal = client.get('/api/coding/import/leetcode/suggestions?q=两数之和', headers=alice)
    assert contest.status_code == 200 and contest.json()[0]['title'] == '两数之和'
    assert personal.status_code == 200 and personal.json()[0]['problem_id'] == 'two-sum'
    assert observed == ['两数之和', '两数之和']


def test_regular_user_can_import_leetcode_problem_for_a_private_question(client, monkeypatch):
    import app.routes.coding as coding

    alice, bob = login(client, 'alice'), login(client, 'bob')
    stage = _stage(client, login(client, 'manager'))
    expected = {
        'title': '两数之和', 'statement': '给定数组。', 'samples': [], 'difficulty': 1,
        'remote_problem_id': 'two-sum', 'remote_platform': 'leetcode', 'judge_mode': 'luogu',
        'source_url': 'https://leetcode.cn/problems/two-sum/',
        'starter_codes': {'cpp11': 'class Solution {};'},
        'source_info': {'platform': 'leetcode', 'question_id': '1'},
    }
    monkeypatch.setattr(coding.leetcode_catalog, 'problem', lambda slug: expected | {'remote_problem_id': slug})
    imported = client.post('/api/coding/import/leetcode', headers=alice, json={'slug': 'two-sum'})
    assert imported.status_code == 200, imported.text
    question = client.post('/api/coding/questions', headers=alice, json={
        'stage_id': stage['id'], 'title': imported.json()['title'], 'statement': imported.json()['statement'],
        'remote_platform': imported.json()['remote_platform'], 'remote_problem_id': imported.json()['remote_problem_id'],
        'source_url': imported.json()['source_url'], 'source_info': imported.json()['source_info'],
        'starter_codes': imported.json()['starter_codes'], 'judge_mode': 'luogu', 'samples': [],
    })
    assert question.status_code == 201, question.text
    assert question.json()['remote_platform'] == 'leetcode'
    assert client.get(f"/api/coding/questions/{question.json()['id']}", headers=bob).status_code == 404
    assert client.post('/api/coding/import/leetcode', headers=alice, json={'slug': '../bad'}).status_code == 422


def test_import_is_explicit_safe_and_reports_upstream_failure(client, monkeypatch):
    from app.services import luogu_catalog
    alice, admin = login(client, 'alice'), login(client, 'manager')
    assert client.post('/api/admin/coding/import-luogu', headers=alice, json={'problem_id': 'P1001'}).status_code == 403
    monkeypatch.setattr(luogu_catalog, 'problem', lambda pid: {'problem_id': pid.upper(), 'title': '求和',
                        'statement': '相加', 'samples': [{'input': '1 2', 'output': '3'}]})
    result = client.post('/api/admin/coding/import-luogu', headers=admin, json={'problem_id': 'p1001'})
    assert result.status_code == 200
    assert result.json()['remote_problem_id'] == 'P1001' and result.json()['judge_mode'] == 'luogu'
    def unavailable(pid):
        raise luogu_catalog.LuoguCatalogError('暂时无法连接洛谷题库，请稍后重试')
    monkeypatch.setattr(luogu_catalog, 'problem', unavailable)
    assert client.post('/api/admin/coding/import-luogu', headers=admin, json={'problem_id': 'P1001'}).status_code == 502
    assert client.post('/api/admin/coding/import-luogu', headers=admin, json={'problem_id': '../bad'}).status_code == 422


def test_seed_idempotency_preserves_admin_edits(client, tmp_path, monkeypatch):
    import json
    from app.db import connect
    from app.services import coding_schema
    from app.services.coding_schema import initialize_coding
    (tmp_path / 'catalog.json').write_text(json.dumps({
        'stages': [{'id': 'seed-fixture', 'title': '初始阶段', 'position': 1000}],
        'questions': [{'source_key': 'seed-fixture-q1', 'stage_id': 'seed-fixture', 'title': '种子题目',
                       'samples': [{'input': '1 2', 'output': '3'}]}]}))
    monkeypatch.setattr(coding_schema, 'ASSETS', tmp_path)
    with connect() as db:
        initialize_coding(db)
        row = db.execute("SELECT * FROM coding_questions WHERE source_key='seed-fixture-q1'").fetchone()
        count = db.execute('SELECT COUNT(*) FROM coding_questions').fetchone()[0]
        db.execute("UPDATE coding_questions SET title='管理员修订',stars=5 WHERE id=?", (row['id'],))
        db.execute("UPDATE coding_stages SET title='阶段修订',position=50 WHERE id='seed-fixture'")
        initialize_coding(db)
        assert db.execute('SELECT COUNT(*) FROM coding_questions').fetchone()[0] == count
        changed = db.execute('SELECT title,stars FROM coding_questions WHERE id=?', (row['id'],)).fetchone()
        assert tuple(changed) == ('管理员修订', 5)
        assert tuple(db.execute("SELECT title,position FROM coding_stages WHERE id='seed-fixture'").fetchone()) == ('阶段修订', 50)


def test_collection_seed_labels_are_membership_scoped_and_preserve_overrides(client, tmp_path, monkeypatch):
    import json
    from app.db import connect
    from app.services import coding_schema
    from app.services.coding_schema import initialize_coding
    admin = login(client, 'manager')
    (tmp_path / 'catalog.json').write_text(json.dumps({
        'stages': [{'id': 'seed-fixture', 'title': '原题阶段', 'position': 1000}],
        'questions': [{'source_key': 'seed-fixture-q1', 'stage_id': 'seed-fixture', 'title': '共享原题',
                       'samples': [{'input': '1', 'output': '1'}]}],
        'collections': [{'id': 'test-collection', 'title': '测试集合', 'description': '历年真题',
                         'items': [{'question_key': 'seed-fixture-q1', 'display_title': '201503-5 最小花费'}]}]}))
    monkeypatch.setattr(coding_schema, 'ASSETS', tmp_path)
    with connect() as db:
        initialize_coding(db)
        membership = db.execute("SELECT * FROM coding_stage_questions WHERE stage_id='test-collection'").fetchone()
        assert membership['display_title'] == '201503-5 最小花费'
        db.execute("UPDATE coding_stage_questions SET position=9,display_title='管理员自定义题名' WHERE stage_id='test-collection'")
        initialize_coding(db)
        saved = db.execute("SELECT position,display_title FROM coding_stage_questions WHERE stage_id='test-collection'").fetchone()
        assert tuple(saved) == (9, '管理员自定义题名')
    result = client.get('/api/coding/questions?stage_id=test-collection', headers=admin)
    assert result.status_code == 200, result.text
    assert result.json()['items'][0]['title'] == '共享原题'
    assert result.json()['items'][0]['display_title'] == '管理员自定义题名'
    summary = client.get('/api/coding/questions?stage_id=test-collection&summary=true', headers=admin)
    assert summary.status_code == 200, summary.text
    assert summary.json()['items'][0]['display_title'] == '管理员自定义题名'


def test_beijing_calendar_and_invalid_update_inputs(client, monkeypatch):
    from app.services import coding_practice
    from datetime import datetime, timezone, date
    from types import SimpleNamespace
    monkeypatch.setattr(coding_practice, 'time', SimpleNamespace(time=lambda: datetime(2026, 11, 14, 16, 1, tzinfo=timezone.utc).timestamp()))
    assert coding_practice.today() == date(2026, 11, 15)
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, alice, stage)
    for patch in ({'stars': 0}, {'stars': True}, {'statement': None}, {'source_url': 'javascript:alert(1)'}, {'judge_mode': 'luogu'}):
        response = client.patch(f"/api/coding/questions/{item['id']}", headers=alice, json={'version': 1, **patch})
        assert response.status_code == 422, response.text
    assert client.patch(f"/api/coding/questions/{item['id']}", headers=alice, json={'stars': 5}).status_code == 422
    assert client.patch(f"/api/admin/coding/stages/{stage['id']}", headers=admin, json={'title': '   '}).status_code == 422


def test_judge_unavailable_after_submission_records_failure(client, monkeypatch):
    from app.services import coding_judge
    _judge(monkeypatch)
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, alice, stage)
    def stopped(language, source, samples):
        raise coding_judge.JudgeUnavailable('Docker 已停止，请稍后重试')
    monkeypatch.setattr(coding_judge, 'evaluate', stopped)
    response = client.post(f"/api/coding/questions/{item['id']}/submissions", headers=alice,
                           json={'source': 'print(3)', 'language': 'python3'})
    assert response.status_code == 503
    history = client.get(f"/api/coding/questions/{item['id']}/submissions", headers=alice).json()['items']
    assert len(history) == 1 and history[0]['status'] == 'System Error'
    assert history[0]['completed'] is not None and history[0]['detail'] == 'Docker 已停止，请稍后重试'


def test_account_deletion_removes_private_code_and_anonymizes_public_contributions(client, monkeypatch):
    from app.db import connect
    _judge(monkeypatch)
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    private = _question(client, alice, stage)
    public = _approve(client, alice, admin, _question(client, alice, stage, title='公开投稿'))
    submission = _solve(client, alice, private['id'])
    client.post('/api/coding/daily', headers=alice)
    uid = client.get('/api/me', headers=alice).json()['id']
    assert client.delete(f'/api/admin/users/{uid}', headers=admin).status_code == 204
    with connect() as db:
        for table in ('coding_submissions', 'coding_daily', 'coding_checkins'):
            assert db.execute(f'SELECT COUNT(*) FROM {table} WHERE user_id=?', (uid,)).fetchone()[0] == 0
        hidden = db.execute('SELECT * FROM coding_questions WHERE id=?', (private['id'],)).fetchone()
        assert hidden['deleted'] and hidden['statement'] == '' and hidden['reference_code'] == '' and hidden['owner_user_id'] is None
        retained = db.execute('SELECT * FROM coding_questions WHERE id=?', (public['id'],)).fetchone()
        assert retained['visibility'] == 'public' and retained['owner_user_id'] is None and not retained['deleted']
        assert db.execute('SELECT user_id FROM coding_contribution_approvals WHERE question_id=?', (public['id'],)).fetchone()[0] is None
    assert client.get(f"/api/coding/submissions/{submission['id']}", headers=admin).status_code == 404


def test_sample_questions_need_cases_and_daily_skips_incomplete_legacy_content(client, monkeypatch):
    from app.db import connect
    from app.services import coding_practice
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    invalid = client.post('/api/coding/questions', headers=alice,
                          json={'stage_id': stage['id'], 'title': '无样例题', 'judge_mode': 'samples'})
    assert invalid.status_code == 422
    valid = _question(client, alice, stage)
    broken = _question(client, alice, stage, title='旧数据缺失样例')
    with connect() as db:
        db.execute("UPDATE coding_questions SET active=0 WHERE visibility='public'")
        db.execute("UPDATE coding_questions SET samples='[]' WHERE id=?", (broken['id'],))
    monkeypatch.setattr(coding_practice.secrets, 'choice', lambda rows: rows[-1])
    daily = client.post('/api/coding/daily', headers=alice)
    assert daily.status_code == 200 and daily.json()['question_id'] == valid['id']


def test_malformed_source_url_is_rejected_without_internal_error(client):
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    result = client.post('/api/coding/questions', headers=alice, json={
        'stage_id': stage['id'], 'title': '来源链接', 'judge_mode': 'samples',
        'samples': [{'input': '', 'output': ''}], 'source_url': 'https://[invalid'})
    assert result.status_code == 422


def test_failed_ledger_write_rolls_back_review_and_reward(client, monkeypatch):
    import pytest
    from app.db import connect
    from app.services import points
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    client.put('/api/admin/coding/settings', headers=admin, json={'questions_per_reward': 1, 'credits_per_reward': 1})
    item = _question(client, alice, stage)
    pending = client.post(f"/api/coding/questions/{item['id']}/submit", headers=alice, json={'version': 1}).json()
    original_adjust = points.adjust
    def unavailable(*args, **kwargs):
        raise RuntimeError('模拟账本写入故障')
    monkeypatch.setattr(points, 'adjust', unavailable)
    with pytest.raises(RuntimeError, match='模拟账本写入故障'):
        client.post(f"/api/admin/coding/questions/{item['id']}/review", headers=admin,
                    json={'version': pending['version'], 'approve': True})
    with connect() as db:
        assert db.execute('SELECT review_status FROM coding_questions WHERE id=?', (item['id'],)).fetchone()[0] == 'pending'
        assert db.execute('SELECT COUNT(*) FROM coding_contribution_approvals').fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM coding_contribution_grants').fetchone()[0] == 0
    monkeypatch.setattr(points, 'adjust', original_adjust)
    assert client.post(f"/api/admin/coding/questions/{item['id']}/review", headers=admin,
                       json={'version': pending['version'], 'approve': True}).status_code == 200
    assert client.get('/api/profile', headers=alice).json()['points'] == 1


def test_changing_judged_content_requires_a_new_pass_but_sorting_and_review_do_not(client, monkeypatch):
    from app.db import connect
    _judge(monkeypatch)
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, admin, stage, official=True)
    with connect() as db:
        db.execute('UPDATE coding_questions SET active=0 WHERE id<>?', (item['id'],))
    client.post('/api/coding/daily', headers=alice)
    original = _solve(client, alice, item['id'])
    changed = client.patch(f"/api/admin/coding/questions/{item['id']}", headers=admin,
                           json={'version': item['version'], 'samples': [{'input': '1 2', 'output': '4'}]}).json()
    assert changed['solved'] is False
    assert client.get(f"/api/coding/questions/{item['id']}", headers=alice).json()['solved'] is False
    assert client.get('/api/coding/home', headers=alice).json()['progress']['solved'] == 0
    assert client.get('/api/coding/home', headers=alice).json()['daily']['solved'] is False
    assert client.post('/api/coding/checkin', headers=alice).status_code == 409
    assert client.get(f"/api/coding/submissions/{original['id']}", headers=alice).json()['status'] == 'Accepted'
    _solve(client, alice, item['id'])
    changed = client.patch(f"/api/admin/coding/questions/{item['id']}", headers=admin,
                           json={'version': changed['version'], 'stars': 5, 'position': 1}).json()
    assert client.get(f"/api/coding/questions/{item['id']}", headers=alice).json()['solved'] is True
    assert client.post('/api/coding/checkin', headers=alice).status_code == 200
    private = _question(client, alice, stage)
    _solve(client, alice, private['id'])
    approved = _approve(client, alice, admin, private)
    assert client.get(f"/api/coding/questions/{approved['id']}", headers=alice).json()['solved'] is True


def test_delayed_remote_callback_only_solves_the_original_content(client):
    from app.db import connect
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    question = _question(client, admin, stage, official=True, judge_mode='luogu', remote_problem_id='P1001')
    with connect() as db:
        db.execute('UPDATE coding_questions SET active=0 WHERE id<>?', (question['id'],))
    client.post('/api/coding/daily', headers=alice)
    started = client.post(f"/api/coding/questions/{question['id']}/submissions", headers=alice,
                          json={'source': 'int main() {}', 'language': 'cpp11'}).json()
    updated = client.patch(f"/api/admin/coding/questions/{question['id']}", headers=admin,
                           json={'version': question['version'], 'remote_problem_id': 'P1002'})
    assert updated.status_code == 200
    response = client.post(f"/api/coding/submissions/{started['id']}/remote-result", headers=alice,
                           json={'remote_submission_id': '767676', 'remote_problem_id': 'P1001', 'status': 'Accepted'})
    assert response.status_code == 200 and response.json()['status'] == 'Accepted'
    home = client.get('/api/coding/home', headers=alice).json()
    assert home['daily']['solved'] is False and home['progress']['solved'] == 0
    assert client.post('/api/coding/checkin', headers=alice).status_code == 409


def test_admin_edit_keeps_pending_submission_in_review_queue(client):
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, alice, stage)
    pending = client.post(f"/api/coding/questions/{item['id']}/submit", headers=alice, json={'version': 1}).json()
    edited = client.patch(f"/api/admin/coding/questions/{item['id']}", headers=admin,
                          json={'version': pending['version'], 'active': False, 'stars': 5})
    assert edited.status_code == 200
    assert edited.json()['review_status'] == 'pending' and edited.json()['visibility'] == 'private'
    queue = client.get('/api/admin/coding/questions?status=pending', headers=admin).json()['items']
    assert any(question['id'] == item['id'] for question in queue)
    assert client.post(f"/api/admin/coding/questions/{item['id']}/review", headers=admin,
                       json={'version': edited.json()['version'], 'approve': True}).status_code == 200


def test_content_revision_upgrade_does_not_assume_unknown_preview_results_are_current(client, monkeypatch):
    from app.db import connect
    from app.services.coding_schema import initialize_coding
    _judge(monkeypatch)
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, alice, stage)
    record = _solve(client, alice, item['id'])
    with connect() as db:
        db.execute('ALTER TABLE coding_questions DROP COLUMN content_version')
        db.execute('ALTER TABLE coding_submissions DROP COLUMN question_content_version')
        initialize_coding(db)
        initialize_coding(db)
        assert db.execute('SELECT content_version FROM coding_questions WHERE id=?', (item['id'],)).fetchone()[0] == 1
        assert db.execute('SELECT question_content_version FROM coding_submissions WHERE id=?', (record['id'],)).fetchone()[0] == 0
    assert client.get(f"/api/coding/questions/{item['id']}", headers=alice).json()['solved'] is False
    assert client.get(f"/api/coding/submissions/{record['id']}", headers=alice).json()['status'] == 'Accepted'


def test_legacy_remote_platform_upgrade_preserves_submissions_and_scopes_remote_ids(client, monkeypatch):
    import sqlite3
    import pytest
    from app.db import connect, initialize

    _judge(monkeypatch)
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, admin, stage, official=True)
    first = _solve(client, alice, item['id'])
    second = _solve(client, alice, item['id'])
    with connect() as db:
        db.execute('DROP INDEX coding_remote_submission')
        db.execute('ALTER TABLE coding_questions DROP COLUMN remote_platform')
        db.execute('ALTER TABLE coding_questions DROP COLUMN starter_codes')
        db.execute('ALTER TABLE coding_submissions DROP COLUMN remote_platform')
        db.execute("CREATE UNIQUE INDEX coding_remote_submission ON coding_submissions(remote_submission_id) WHERE remote_submission_id<>''")
        db.execute("UPDATE coding_submissions SET remote_submission_id='legacy-42' WHERE id=?", (first['id'],))
        original = dict(db.execute('SELECT * FROM coding_submissions WHERE id=?', (first['id'],)).fetchone())
        count = db.execute('SELECT COUNT(*) FROM coding_submissions').fetchone()[0]

    initialize()
    initialize()

    with connect() as db:
        migrated = dict(db.execute('SELECT * FROM coding_submissions WHERE id=?', (first['id'],)).fetchone())
        assert migrated.pop('remote_platform') == 'luogu'
        assert migrated == original
        assert db.execute('SELECT COUNT(*) FROM coding_submissions').fetchone()[0] == count
        question = db.execute('SELECT remote_platform,starter_codes FROM coding_questions WHERE id=?', (item['id'],)).fetchone()
        assert tuple(question) == ('luogu', '{}')
        for table, field in [('coding_questions', 'remote_platform'), ('coding_questions', 'starter_codes'),
                             ('coding_submissions', 'remote_platform')]:
            columns = {row['name']: row['type'] for row in db.execute(f'PRAGMA table_info({table})')}
            assert columns[field] == 'TEXT'
        db.execute("UPDATE coding_submissions SET remote_platform='leetcode',remote_submission_id='legacy-42' WHERE id=?", (second['id'],))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE coding_submissions SET remote_platform='luogu' WHERE id=?", (second['id'],))
        for table, row_id in [('coding_questions', item['id']), ('coding_submissions', first['id'])]:
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(f"UPDATE {table} SET remote_platform='unsupported' WHERE id=?", (row_id,))


def test_leetcode_custom_run_uses_function_adapter_and_preserves_submission_history(client, monkeypatch):
    from app.services import coding_judge, leetcode_catalog
    alice, admin = login(client, 'alice'), login(client, 'manager')
    stage = _stage(client, admin)
    item = _question(client, admin, stage, official=True, judge_mode='luogu', remote_platform='leetcode',
        remote_problem_id='two-sum', source_url='https://leetcode.cn/problems/two-sum/',
        source_info={'platform': 'leetcode', 'question_id': '1'}, samples=[])
    meta = {'name': 'twoSum', 'params': [{'name': 'nums', 'type': 'integer[]'}, {'name': 'target', 'type': 'integer'}], 'return': {'type': 'integer[]'}}
    fetched, observed = [], []
    monkeypatch.setattr(leetcode_catalog, 'problem', lambda slug: fetched.append(slug) or {'source_info': {'leetcode_metadata': meta}})
    def evaluate(language, source, cases, **kwargs):
        observed.append((source, cases, kwargs))
        return {'status': 'Accepted', 'passed_cases': 1, 'total_cases': 1, 'cases': [{'input': '0', 'expected_output': '[0,1]', 'actual_output': '[0,1]', 'status': 'Accepted'}]}
    monkeypatch.setattr(coding_judge, 'evaluate', evaluate)
    payload = {'language': 'cpp11', 'source': 'class Solution {};', 'cases': [{'input': 'nums=[2,7], target=9', 'output': '[0,1]'}]}
    response = client.post(f"/api/coding/questions/{item['id']}/run", headers=alice, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()['cases'][0]['input'] == payload['cases'][0]['input']
    assert observed[0][2] == {'structured': True}
    assert 'Solution().twoSum' in observed[0][0]
    assert fetched == ['two-sum']
    response = client.post(f"/api/coding/questions/{item['id']}/run", headers=alice, json=payload)
    assert response.status_code == 200
    assert fetched == ['two-sum']
    assert client.get(f"/api/coding/questions/{item['id']}/submissions", headers=alice).json()['items'] == []
    payload['cases'][0]['input'] = 'nums=[2,7]'
    response = client.post(f"/api/coding/questions/{item['id']}/run", headers=alice, json=payload)
    assert response.status_code == 422 and '参数' in response.json()['detail']
    assert len(observed) == 2


def test_leetcode_authoring_rejects_stdin_style_cases(client):
    admin = login(client, 'manager')
    stage = _stage(client, admin)
    result = client.post('/api/admin/coding/questions', headers=admin, json={
        'stage_id': stage['id'], 'title': '两数之和', 'statement': '函数题', 'judge_mode': 'luogu',
        'remote_platform': 'leetcode', 'remote_problem_id': 'two-sum', 'source_url': 'https://leetcode.cn/problems/two-sum/',
        'source_info': {'platform': 'leetcode', 'question_id': '1', 'leetcode_metadata': {
            'name': 'twoSum', 'params': [{'name': 'nums', 'type': 'integer[]'}, {'name': 'target', 'type': 'integer'}], 'return': {'type': 'integer[]'}}},
        'samples': [{'input': '2 7\n9', 'output': '0 1'}]})
    assert result.status_code == 422, result.text
    assert '用例 1' in result.json()['detail']


def test_dashboard_without_judge_skips_probe_and_preserves_shared_stage_progress(client, monkeypatch):
    from app.services import coding_judge
    alice = login(client, 'alice')
    monkeypatch.setattr(coding_judge, 'availability', lambda: {'available': True})
    full = client.get('/api/coding/home', headers=alice).json()
    assert full.pop('judge')['available']
    def unexpected_probe():
        raise AssertionError('browsing a question list must not start Docker')
    monkeypatch.setattr(coding_judge, 'availability', unexpected_probe)
    listing = client.get('/api/coding/home?include_judge=false', headers=alice).json()
    assert listing.pop('judge') is None
    assert listing == full
    assert sum(stage['total'] for stage in listing['stages']) > listing['progress']['total']
